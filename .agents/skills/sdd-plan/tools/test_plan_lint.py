#!/usr/bin/env python3
"""合法样本与变异回归；测试在内存中修改计划，不修改磁盘文件。"""
import contextlib
import importlib.util
import io
import re
from pathlib import Path
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parent
MODULE = importlib.util.spec_from_file_location("plan_lint", TOOLS / "plan_lint.py")
lint = importlib.util.module_from_spec(MODULE)
MODULE.loader.exec_module(lint)
READY = TOOLS / "fixtures/specs/p00-901-demo-plan-ready"
DRAFT = TOOLS / "fixtures/specs/p00-900-demo-plan-readable"


class PlanLintTests(unittest.TestCase):
    def run_plan(self, text=None, directory=READY, spec_text=None):
        original = lint._read

        def read(path):
            if text is not None and Path(path).name == "plan.md":
                return text
            if spec_text is not None and Path(path).name == "spec.md":
                return spec_text
            return original(path)

        output = io.StringIO()
        with patch.object(lint, "_read", side_effect=read), contextlib.redirect_stdout(output):
            code = lint.main([str(directory)])
        return code, output.getvalue()

    def ready(self):
        return (READY / "plan.md").read_text(encoding="utf-8")

    def assert_rejected(self, text, rule):
        code, output = self.run_plan(text)
        self.assertEqual(code, 1, output)
        self.assertIn("FAIL  " + rule, output)

    def test_spec_r_entries_without_checkbox_and_legacy_checkbox(self):
        base = (READY / "spec.md").read_text(encoding="utf-8")
        plain = base.replace("- [ ] **R1**", "- **R1**").replace("- [ ] **R2**", "- **R2**")
        for label, spec_text in (("current", plain), ("legacy", base)):
            with self.subTest(label=label):
                code, output = self.run_plan(spec_text=spec_text)
                self.assertEqual(code, 0, output)
        self.assertEqual(lint._SPEC_R.findall(lint.split_sections(plain)[4]), ["1", "2"])
        missing = plain.replace("- **R2**", "- **R3**")
        code, output = self.run_plan(spec_text=missing)
        self.assertEqual(code, 1, output)
        self.assertIn("FAIL  L11", output)

    def test_positive_states(self):
        for directory, text in ((DRAFT, None), (READY, None),
                                (READY, self.ready().replace("`design-ok`", "`approved`"))):
            with self.subTest(directory=directory, approved=text is not None):
                code, output = self.run_plan(text, directory)
                self.assertEqual(code, 0, output)

    def test_legacy_and_mixed_labels(self):
        aliases = (
            ("用户会看到的变化", "你会看到什么"),
            ("需要用户决定的事项", "需要你拍板"),
            ("需要用户确认的例外", "需要你同意"),
            ("Agent 遵循的既有规范", "我自己照做"),
        )
        for directory in (DRAFT, READY):
            original = (directory / "plan.md").read_text(encoding="utf-8")
            variants = [original.replace(new, old) for new, old in aliases]
            legacy = original
            for new, old in aliases:
                legacy = legacy.replace(new, old)
            for text in variants + [legacy]:
                with self.subTest(directory=directory, text=text):
                    code, output = self.run_plan(text, directory)
                    self.assertEqual(code, 0, output)

    def test_no_decisions_new_and_legacy(self):
        original = self.ready()
        start = original.index("| 覆盖 [docs/standards/coding.md]")
        end = original.index("\n", start)
        text = original[:start] + original[end:]
        text = text.replace("**需要用户决定的事项**：见 2.1 的 1 条。", "**无需用户决定**。")
        for label in ("无需用户决定", "无需你拍板"):
            with self.subTest(label=label):
                code, output = self.run_plan(text.replace("无需用户决定", label))
                self.assertEqual(code, 0, output)

    def test_legacy_decision_checks_remain_active(self):
        for label in ("需要用户决定的事项", "需要你拍板"):
            text = self.ready().replace("**需要用户决定的事项**：见 2.1 的 1 条。", "**%s**：\n\n1. 确认产物格式。" % label)
            self.assert_rejected(text, "L10")
        for label in ("无需用户决定", "无需你拍板"):
            text = self.ready().replace("**需要用户决定的事项**：见 2.1 的 1 条。", "**%s**。" % label)
            self.assert_rejected(text, "L10")

    def test_design_prose_checks_paragraphs_and_list_items(self):
        def with_design(body):
            return self.ready().replace('### 3.2 决策', '\n' + body + '\n\n### 3.2 决策')

        actions = ['系统检查文件；缺列时说明原因。', '入口保存结果;随后通知用户。']
        long_sentence = '如果导入文件缺少必填列，导入入口会告诉用户缺少哪一列，并说明需要怎样修改文件。'
        for paragraph in (' '.join(actions), '\n'.join(actions), '- ' + '\n  '.join(actions), long_sentence * 4):
            with self.subTest(paragraph=paragraph):
                code, output = self.run_plan(with_design(paragraph))
                self.assertEqual(code, 1, output)
                self.assertIn('FAIL  L10', output)
                self.assertIn('第 3.1 节', output)

        for body in ('\n\n'.join(actions), '- ' + '\n- '.join(actions),
                     '\n'.join('- ' + long_sentence for _ in range(4)),
                     '<!-- 示例；示例； -->\n~~~mermaid\nflowchart LR; A-->B;\n~~~',
                     '系统读取 `a;b;c` 和 ``x`;y;z``。参见[格式](https://example.org/a;b;c)。'):
            with self.subTest(body=body):
                code, output = self.run_plan(with_design(body))
                self.assertEqual(code, 0, output)

    def test_visible_quotes_do_not_leak_into_later_sections(self):
        for visible in ("用户会看到的变化", "你会看到什么"):
            for pitch in ("需要用户决定的事项", "需要你拍板"):
                text = self.ready().replace("用户会看到的变化", visible).replace("需要用户决定的事项", pitch)
                text = text.replace("| R1 | 同目录下多出一个 |", "| R1 | 见 2.1 的 1 条。 |")
                self.assert_rejected(text, "L11")

    def test_visible_quotes_stop_at_any_standalone_heading(self):
        for heading in ("**怎么做到**", "**实现方式**", "**这样安排的原因**",
                        "**代价**", "**代价与放弃**", "**其他说明**", "### 补充说明"):
            with self.subTest(heading=heading):
                text = self.ready().replace("**怎么做到**", heading)
                text = text.replace("同目录下多出一个 `report.tsv`", "会生成报告文件")
                text = text.replace(heading + "：", heading + "：同目录下多出一个。")
                self.assert_rejected(text, "L11")

    def test_visible_list_emphasis_and_blank_lines_are_legal(self):
        text = self.ready().replace("- 跑一次导入命令，", "- **运行结果**：跑一次导入命令，")
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)

    def test_visible_continuation_emphasis_is_legal(self):
        text = self.ready().replace("- 跑一次导入命令，同目录下多出一个", "- 跑一次导入命令，\n  **运行结果**：同目录下多出一个")
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)

    def test_empty_visible_section_does_not_consume_next_heading(self):
        text = self.ready()
        start = text.index("- 跑一次导入命令，")
        end = text.index("**怎么做到**")
        text = text[:start] + text[end:]
        text = text.replace("**怎么做到**：", "**实现方式**：同目录下多出一个，第一列是出错的行内容。")
        self.assert_rejected(text, "L11")

    def test_generic_clause_identifiers_and_ranges(self):
        cases = (
            ("REPORT-01 FORM-02", ["REPORT-01", "FORM-02"]),
            ("UI-98–UI-100", ["UI-98", "UI-99", "UI-100"]),
            ("REPORT-01–REPORT-03", ["REPORT-01", "REPORT-02", "REPORT-03"]),
            ("FORM-03–01", ["FORM-01", "FORM-02", "FORM-03"]),
            ("DATA-ACCESS-1–DATA-ACCESS-3", ["DATA-ACCESS-1", "DATA-ACCESS-2", "DATA-ACCESS-3"]),
            ("UI-01–FSD-03", ["UI-01", "FSD-03"]),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(lint.clause_ids(text), expected)

    def test_generic_override_conflicts_are_rejected(self):
        for prefix in ("REPORT", "FORM", "DATA-ACCESS", "UI", "FSD"):
            with self.subTest(prefix=prefix):
                text = self.ready().replace("FSD-04", prefix + "-02")
                text = text.replace("FSD-01–FSD-03", prefix + "-01–" + prefix + "-03")
                self.assert_rejected(text, "L04")
                qualified = text.replace("三行文件头、需求锚点、镜像测试。", "仅沿用文件头要求。")
                code, output = self.run_plan(qualified)
                self.assertEqual(code, 0, output)

    def test_missing_risks_in_both_delivery_states(self):
        for state in ("design-ok", "approved"):
            text = self.ready().replace("`design-ok`", "`%s`" % state)
            self.assert_rejected(text.split("## 6.")[0] + "## 6. 风险与回滚\n", "L08")

    def test_missing_crosscheck(self):
        text = self.ready()
        self.assert_rejected(text[:text.index("**对证**")], "L08")

    def test_pending_crosscheck_is_not_claimed_as_semantic_pass(self):
        text = self.ready()
        code, output = self.run_plan(text[:text.index("**对证**")] + "**对证**：未运行\n")
        self.assertEqual(code, 0, output)

    def test_empty_verification(self):
        text = self.ready()
        text = text.replace("`flutter test test/report_test.dart`：跑完同目录出现报告文件。", "—")
        self.assert_rejected(text, "L06")

    def test_no_checks_is_explicit_and_implementation_task_needs_no_check(self):
        text = self.new_format()
        text = re.sub(r'^  - 验证：[^\n]*$', '  - 验证：—', text, flags=re.MULTILINE)
        text = re.sub(r'^- 自动验证：[^\n]*$', '- 自动验证：未安排', text, flags=re.MULTILINE)
        text = text.replace('- 手工步骤：—', '- 手工步骤：未安排')
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)
        self.assert_rejected(text.replace('- 手工步骤：未安排', '- 手工步骤：—', 1), 'L06')

    def test_check_arrangement_must_match_tasks(self):
        original = self.new_format()
        text = re.sub(r'^  - 验证：[^\n]*$', '  - 验证：—', original, flags=re.MULTILINE)
        self.assert_rejected(text, 'L06')  # 有检查方法，却没有对应的检查任务。
        other = original.replace('- 自动验证：`flutter test test/report_test.dart`：跑完同目录出现报告文件。',
                                 '- 自动验证：未安排', 1)
        other = other.replace('- 手工步骤：—', '- 手工步骤：未安排', 1)
        self.assert_rejected(other, 'L06')  # 声称不安排检查，任务却安排了检查。

    def test_empty_task_and_unreferenced_inventory_rejected(self):
        text = self.new_format().replace('  - 改动：新建 `lib/report.dart`、`test/report_test.dart`（含文件写出断言）。',
                                         '  - 改动：—')
        text = text.replace('  - 验证：`flutter test test/report_test.dart`：跑完同目录出现报告文件。',
                            '  - 验证：—')
        self.assert_rejected(text, 'L05')
        listed = self.new_format().replace('### 3.4 边界',
            '#### 新增文件\n- 文件：`src/extra.py`\n- 操作：新建\n- 职责：辅助解析。\n\n### 3.4 边界')
        self.assert_rejected(listed, 'L05')

    def with_separate_check_task(self, executor_line='  - 执行者：主 Agent\n'):
        text = re.sub(r'^  - 验证：[^\n]*$', '  - 验证：—', self.new_format(), flags=re.MULTILINE)
        marker = '## 5. R → 验证'
        check_task = ('- [ ] **T3** 集中检查\n'
                      '  - 改动：—\n'
                      '  - 验证：`flutter test test/report_test.dart`：相关用例通过。\n'
                      + executor_line +
                      '  - 覆盖：R1、R2\n'
                      '  - 依赖：T1、T2\n\n')
        text = text.replace(marker, check_task + marker)
        text = text.replace('- 任务：T1', '- 任务：T1、T3', 1)
        text = text.replace('- 任务：T2', '- 任务：T2、T3', 1)
        return text

    def test_separate_check_task_needs_no_change_path(self):
        code, output = self.run_plan(self.with_separate_check_task())
        self.assertEqual(code, 0, output)

    def test_check_task_requires_valid_executor(self):
        for executor in ('主 Agent', '子 Agent', '用户'):
            with self.subTest(executor=executor):
                code, output = self.run_plan(
                    self.with_separate_check_task('  - 执行者：%s\n' % executor))
                self.assertEqual(code, 0, output)
        self.assert_rejected(self.with_separate_check_task(''), 'L05')
        self.assert_rejected(self.with_separate_check_task('  - 执行者：审查 Agent\n'), 'L05')
        self.assert_rejected(self.with_separate_check_task(
            '  - 执行者：主 Agent\n  - 执行者：子 Agent\n'), 'L05')

    def test_implementation_task_must_not_set_executor(self):
        self.assert_rejected(
            self.ready().replace('  - 依赖：—', '  - 依赖：—\n  - 执行者：主 Agent'), 'L05')

    def test_placeholder_verification(self):
        text = self.ready().replace("`flutter test test/report_test.dart`：跑完同目录出现报告文件。", "<验证命令>")
        self.assert_rejected(text, "L06")

    def test_incomplete_verification_row(self):
        text = self.ready().replace("| R1 | T1 | `flutter test test/report_test.dart`：跑完同目录出现报告文件。 | — |", "| R1 | T1 |")
        self.assert_rejected(text, "L06")

    def test_unlisted_paths(self):
        for path in ("src/unlisted.py", "cmd/main.go", "package.json", ".env", "Makefile", "文档/验收 数据.txt"):
            with self.subTest(path=path):
                text = self.ready().replace("  - 改动：新建 `lib/report.dart`", "  - 改动：新建 `%s`、`lib/report.dart`" % path)
                self.assert_rejected(text, "L05")

    def test_generic_listed_paths(self):
        for path in ("src/report.py", "cmd/main.go", "package.json", ".gitignore", "Makefile", "文档/验收 数据.txt"):
            with self.subTest(path=path):
                text = self.ready().replace("lib/report.dart", path)
                code, output = self.run_plan(text)
                self.assertEqual(code, 0, output)

    def test_multiple_paths_in_one_inventory_cell(self):
        text = self.ready().replace("| `lib/report.dart` |", "| `lib/report.dart`、`src/helper.py` |")
        text = text.replace("  - 改动：新建 `lib/report.dart`", "  - 改动：新建 `src/helper.py`、`lib/report.dart`")
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)

    def test_missing_backticks(self):
        self.assert_rejected(self.ready().replace("  - 改动：修改 `test/report_test.dart`", "  - 改动：修改 test/report_test.dart"), "L05")

    def test_noncanonical_paths(self):
        for path in ("../escape.py", "/tmp/code.py", "src//x.py", "src/./x.py", "src/*.py", "C:/code.py"):
            with self.subTest(path=path):
                self.assert_rejected(self.ready().replace("lib/report.dart", path), "L05")

    def test_override_decision_source_need_not_repeat_override(self):
        for fixed_fields in (False, True):
            for state in ('design-ok', 'approved'):
                with self.subTest(fixed_fields=fixed_fields, state=state):
                    text = self.new_format() if fixed_fields else self.ready()
                    text = text.replace('`design-ok`', '`%s`' % state)
                    text = text.replace('- 来源：覆盖', '- 来源：Agent 自定') if fixed_fields else text.replace(
                        '| 覆盖 | 下一个需要表格产物的 spec |',
                        '| Agent 自定 | 下一个需要表格产物的 spec |')
                    code, output = self.run_plan(text)
                    self.assertEqual(code, 0, output)

    def reference_only_plan(self, fixed_fields, state):
        """保留 2.1 的覆盖例外，3.2 仅引用它，不重复选择与放弃。"""
        text = self.new_format() if fixed_fields else self.ready()
        text = text.replace('`design-ok`', '`%s`' % state)
        start = text.index('### 3.2')
        end = text.index('### 3.3', start)
        return text[:start] + '### 3.2 决策\n\n- 沿用第 2.1 节的报告格式例外，无新增取舍。\n\n' + text[end:]

    def test_override_reference_without_new_decision_is_legal(self):
        for fixed_fields in (False, True):
            for state in ('design-ok', 'approved'):
                with self.subTest(fixed_fields=fixed_fields, state=state):
                    code, output = self.run_plan(self.reference_only_plan(fixed_fields, state))
                    self.assertEqual(code, 0, output)

    def test_override_reference_still_requires_exception_reason(self):
        for fixed_fields in (False, True):
            for state in ('design-ok', 'approved'):
                with self.subTest(fixed_fields=fixed_fields, state=state):
                    text = self.reference_only_plan(fixed_fields, state)
                    self.assert_rejected(text.replace('使用方按制表符解析', ''), 'L04')

    def test_override_reference_still_requires_judgable_return_condition(self):
        for fixed_fields in (False, True):
            for state in ('design-ok', 'approved'):
                for condition in lint.VAGUE_DECAY:
                    with self.subTest(fixed_fields=fixed_fields, state=state, condition=condition):
                        text = self.reference_only_plan(fixed_fields, state)
                        self.assert_rejected(text.replace('下一个需要表格产物的 spec', condition), 'L04')

    def test_override_reference_still_requires_valid_override_target(self):
        target = '[docs/standards/coding.md](<../../docs/standards/coding.md>) FSD-04'
        for fixed_fields in (False, True):
            for state in ('design-ok', 'approved'):
                for invalid in ('通用格式要求', 'docs/standards/missing.md REPORT-01'):
                    with self.subTest(fixed_fields=fixed_fields, state=state, invalid=invalid):
                        text = self.reference_only_plan(fixed_fields, state)
                        self.assertIn(target, text)
                        self.assert_rejected(text.replace(target, invalid, 1), 'L04')

    def test_explicit_decisions_require_all_fields(self):
        for fixed_fields in (False, True):
            for state in ('design-ok', 'approved'):
                for index, field in enumerate(lint.DECISION_FIELDS):
                    for missing in (False, True):
                        with self.subTest(fixed_fields=fixed_fields, state=state,
                                          field=field, missing=missing):
                            text = self.new_format() if fixed_fields else self.ready()
                            text = text.replace('`design-ok`', '`%s`' % state)
                            start = text.index('### 3.2')
                            end = text.index('### 3.3', start)
                            decision = text[start:end]
                            if fixed_fields:
                                decision = re.sub(r'^- %s：[^\n]*' % field,
                                                  '' if missing else '- %s：' % field,
                                                  decision, flags=re.MULTILINE)
                            else:
                                row = next(line for line in decision.splitlines() if line.startswith('| 产物格式 |'))
                                cells = row.split('|')
                                if missing:
                                    del cells[index + 1]
                                else:
                                    cells[index + 1] = ' '
                                decision = decision.replace(row, '|'.join(cells))
                            self.assert_rejected(text[:start] + decision + text[end:], 'L08')

    def test_empty_decision_subsection_in_both_delivery_states(self):
        for fixed_fields in (False, True):
            for state in ('design-ok', 'approved'):
                with self.subTest(fixed_fields=fixed_fields, state=state):
                    text = self.reference_only_plan(fixed_fields, state)
                    text = text.replace('- 沿用第 2.1 节的报告格式例外，无新增取舍。', '')
                    self.assert_rejected(text, 'L08')

    def test_empty_design_subsection(self):
        text = self.ready().replace("不引入依赖，不改 `analysis_options.yaml`。", "")
        self.assert_rejected(text, "L08")

    def test_invalid_inventory_row(self):
        text = self.ready().replace("| `lib/report.dart` |", "| lib/report.dart |")
        self.assert_rejected(text, "L05")

    def test_manual_only_verification_is_legal(self):
        text = self.ready().replace("| `flutter test test/report_test.dart`：跑完同目录出现报告文件。 | — |", "| — | 准备三行输入，以命令入口运行，打开同目录报告确认文件存在。 |")
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)

    def new_format(self, directory=READY):
        """在内存中将测试样本转换为固定字段记录。"""
        text = (directory / 'plan.md').read_text(encoding='utf-8')
        schemas = iter((('Spec', 'Status'), ('R', '落点'), lint.AGREE_FIELDS,
                        lint.FOLLOW_FIELDS, lint.DECISION_FIELDS, lint.FILE_FIELDS,
                        lint.COVERAGE_FIELDS, lint.RISK_FIELDS))

        def convert(match):
            fields = next(schemas)
            rows = lint.grid_rows(match[0])
            if fields == ('Spec', 'Status'):
                return '\n'.join('- %s：%s' % tuple(row) for row in rows) + '\n'
            records = []
            for index, row in enumerate(rows, 1):
                if fields == lint.FOLLOW_FIELDS:
                    row = ['[docs/standards/coding.md](<../../docs/standards/coding.md>)',
                           'FSD-01–FSD-03', '三行文件头、需求锚点、镜像测试。']
                records.append('#### 记录%d\n\n%s\n' % (index, '\n'.join(
                    '- %s：%s' % pair for pair in zip(fields, row))))
            return '\n'.join(records)

        text = re.sub(r'^- `docs/standards/coding.md`[^\n]*\n', '', text, flags=re.MULTILINE)
        return re.sub(r'(?:^\|[^\n]*\n)+', convert, text, flags=re.MULTILINE)

    def test_new_format_positive_states(self):
        for directory, status in ((DRAFT, 'draft'), (READY, 'design-ok'), (READY, 'approved')):
            with self.subTest(status=status):
                text = self.new_format(directory).replace('`design-ok`', '`%s`' % status)
                code, output = self.run_plan(text, directory)
                self.assertEqual(code, 0, output)

    def test_new_format_preserves_pipes_backticks_and_continuations(self):
        text = self.new_format().replace(
            '- 自动验证：`flutter test test/report_test.dart`：跑完同目录出现报告文件。',
            '- 自动验证：`flutter test | tee report.log`：跑完同目录出现报告文件。\n'
            '  同时检查 `report.tsv`，内容包含 a|b。')
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)
        rows = lint.record_rows('#### 测试\n- 命令：`a | b`\n  继续 `c|d`\n', ('命令',))
        self.assertEqual(rows, [['`a | b`\n继续 `c|d`']])

    def test_new_format_missing_and_duplicate_fields(self):
        for field, value, rule in (
            ('这次要打破什么', '覆盖 docs/standards/coding.md FSD-04', 'L04'),
            ('出处', 'docs/standards/coding.md', 'L04'),
            ('决策', '产物格式', 'L08'), ('文件', '`lib/report.dart`', 'L05'),
            ('自动验证', '`run | check`', 'L06'), ('风险', '报告不完整', 'L08'),
            ('落点', '同目录下多出一个', 'L11')):
            with self.subTest(field=field):
                text = self.new_format()
                self.assert_rejected(re.sub(r'^- %s：[^\n]*\n' % field, '', text,
                                            count=1, flags=re.MULTILINE), rule)
                self.assert_rejected(text.replace('- %s：' % field,
                                     '- %s：%s\n- %s：' % (field, value, field), 1), rule)

    def test_new_format_duplicate_header_and_files(self):
        text = self.new_format()
        self.assert_rejected(text.replace('- Status：', '- Status：`draft`\n- Status：'), 'L01')
        self.assert_rejected(text.replace('#### 记录2\n\n- 文件：`test/report_test.dart`',
                                         '#### 记录2\n\n- 文件：`lib/report.dart`'), 'L05')

    def test_new_format_cross_mapping_still_checked(self):
        text = self.new_format()
        self.assert_rejected(text.replace('- 任务：T1', '- 任务：T2'), 'L06')
        self.assert_rejected(text.replace('- 任务：T1', '- 任务：T1、T2'), 'L06')
        self.assert_rejected(text.replace('  - 覆盖：R1', '  - 覆盖：R2\n  - 覆盖：R1'), 'L05')
        self.assert_rejected(text.replace('FSD-01–FSD-03', 'FSD-01–FSD-04'), 'L04')
        self.assert_rejected(text.replace('- 落点：同目录下多出一个', '- 落点：与实际显示不一致'), 'L11')
        self.assert_rejected(text.replace('  - 改动：新建 `lib/report.dart`',
                                         '  - 改动：新建 `lib/unknown.dart`'), 'L05')

    def test_new_format_unknown_fields_and_missing_record_heading(self):
        text = self.new_format()
        self.assert_rejected(text.replace('- 操作：新建', '- 行为：新建', 1), 'L05')
        self.assert_rejected(text.replace('#### 记录1\n\n- 风险：', '- 风险：'), 'L08')
        self.assert_rejected(text.replace('#### 记录1\n\n- 出处：', '- 出处：'), 'L04')

    def test_new_format_manual_only_and_no_exception(self):
        text = self.new_format()
        text = re.sub(r'^- 自动验证：[^\n]*$', '- 自动验证：—', text, flags=re.MULTILINE)
        text = text.replace('- 手工步骤：—', '- 手工步骤：运行入口后打开报告，核对文件与两列内容。')
        start = text.index('#### 记录1', text.index('### 2.1'))
        end = text.index('### 2.2', start)
        text = text[:start] + '无。\n\n' + text[end:]
        text = text.replace('**需要用户决定的事项**：见 2.1 的 1 条。', '**无需用户决定**。')
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)

    def filled_template(self):
        text = (TOOLS.parent / 'templates/plan.md').read_text(encoding='utf-8')
        replacements = {
            '<spec slug>': 'demo-plan-ready', 'pNN-NNN-<slug>': READY.name,
            '<默认状态下的具体结果>': '跑一次导入命令，同目录下多出一个 report.tsv。',
            '<其他状态或操作产生的具体差别>': '第一列是出错的行内容，第二列是失败原因。',
            '<数据从哪来、谁处理、状态和边界在哪里>': '命令读入并解析记录，结束时写报告。',
            '<相比放弃的做法，实际减少或增加什么工作>': '全部读完再写出，避免留下半份报告。',
            '<需要付出什么、哪些只能手工判断>': '需要在内存中保留整份结果。',
            '<照抄“用户会看到的变化”中的 6–20 字>': '同目录下多出一个',
            '无 —— 见「代价」段': '第一列是出错的行内容',
            '<例外名称>': '报告格式',
            '<覆盖 docs/standards/report.md REPORT-01，或仅本次等>':
                '覆盖 docs/standards/coding.md FSD-04：使用 TSV',
            '<具体理由>': '使用方按制表符读取', '<可判断的条件>': '下一个报告需求',
            '<规范主题>': '文件头', 'docs/standards/<name>.md': 'docs/standards/coding.md',
            '<条款号>': 'FSD-01–FSD-03', '<本次适用的要求及范围>': '文件头与需求锚点。',
        }
        for before, after in replacements.items():
            text = text.replace(before, after)
        return text

    def test_actual_template_filled_as_draft(self):
        text = lint._COMMENT.sub('', self.filled_template())
        text = text[:text.index('## 3. 设计')] + '\n'.join(
            '## %d. %s\n' % (number, title) for number, title in (
                (3, '设计'), (4, '任务'), (5, 'R → 验证'), (6, '风险与回滚')))
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)

    def test_actual_template_filled_as_complete_delivery(self):
        text = self.filled_template().replace('- Status：`draft`', '- Status：`design-ok`')
        text = text.replace('- <这一条决定什么>：<在这个场景下，谁怎么做>', '- 无。')
        sections = lint.split_sections(text)
        design = sections[3]
        subs = lint.split_subsections(design)
        content = {
            '3.1': '\n**架构模式与边界**\n\n导入入口负责接收输入，报告生成负责解析记录并写出报告。\n'
                   '\n```mermaid\nflowchart LR\n  入口[导入入口·已有] ==> 报告[报告生成·新增]\n```\n'
                   '图例：箭头从调用方指向被调用方，不表示时间顺序。\n\n'
                   '**组件说明**\n\n#### 导入入口：接收文件路径的已有命令\n'
                   '- 状态：已有\n- 作用：接收输入路径并调用报告生成。\n'
                   '- 代码位置：`bin/import.dart`，保留，不在本次改动范围。\n- 关键依赖：报告生成。\n\n'
                   '#### 报告生成：解析记录并写出结果\n- 状态：新增\n'
                   '- 作用：解析记录，收集失败原因并写出两列报告。\n'
                   '- 代码位置：`lib/report.dart`\n- 关键依赖：无新增第三方库。\n\n'
                   '**关键数据流或交互流程**\n\n```mermaid\nsequenceDiagram\n'
                   '  participant 入口 as 导入入口\n  participant 报告 as 报告生成\n'
                   '  入口->>报告: 输入路径\n  报告-->>入口: 报告写出完成\n```\n',
            '3.2': '\n沿用第 2.1 节的报告格式例外，无新增取舍。\n',
            '3.3': '\n**相关目录结构**\n\n```text\nbin/\n└── import.dart  # 保留\n'
                   'lib/\n└── report.dart  # 新建\ntest/\n└── report_test.dart  # 新建\n'
                   '```\n\n**逐文件职责**\n\n'
                   '#### 报告实现\n- 文件：`lib/report.dart`\n- 操作：新建\n- 职责：解析并写出报告。\n\n'
                   '#### 报告断言\n- 文件：`test/report_test.dart`\n- 操作：新建\n- 职责：文件与两列断言。\n',
            '3.4': '\n不增加依赖，不修改其他配置。\n',
        }
        for key, body in subs.items():
            design = design.replace(body, body + content[key], 1)
        text = text.replace(sections[3], design, 1)
        tasks = ('\n- [ ] **T1** 实现报告及断言\n'
                 '  - 改动：`lib/report.dart`、`test/report_test.dart`\n'
                 '  - 验证：—\n  - 覆盖：R1、R2\n  - 依赖：—\n\n'
                 '- [ ] **T2** 检查报告\n  - 改动：—\n'
                 '  - 验证：`flutter test test/report_test.dart` → 文件与两列断言通过。\n'
                 '  - 执行者：主 Agent\n  - 覆盖：R1、R2\n  - 依赖：T1\n')
        text = text.replace(sections[4], sections[4] + tasks, 1)
        coverage = ''.join('\n#### %s 检查安排\n- R：%s\n- 任务：T1、T2\n'
                           '- 自动验证：`flutter test test/report_test.dart` → 报告断言通过。\n'
                           '- 手工步骤：—\n' % (rid, rid) for rid in ('R1', 'R2'))
        text = text.replace(sections[5], sections[5] + coverage, 1)
        text += ('\n#### 中断风险\n- 风险：报告中断写出。\n- 触发信号：文件行数不足。\n'
                 '- 应对：移除不完整报告，保留输入后重新运行。\n\n**对证**：B，第1/3次，未运行。\n')
        self.assertNotRegex(lint._COMMENT.sub('', text), r'<[^>]+>')
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)
        without_diagrams = re.sub(r'```mermaid\n.*?\n```',
                                  '流程简单，直接调用报告生成并等待写出完成，无需图示。',
                                  text, flags=re.DOTALL)
        code, output = self.run_plan(without_diagrams)
        self.assertEqual(code, 0, output)

    def test_default_decision_plain_item_is_legal(self):
        text = self.new_format()
        start = text.index('### 3.2')
        end = text.index('### 3.3', start)
        text = text[:start] + '### 3.2 决策\n\n- 默认使用现有命令入口，不增加新取舍。\n\n' + text[end:]
        exception_start = text.index('#### 记录1', text.index('### 2.1'))
        exception_end = text.index('### 2.2', exception_start)
        text = text[:exception_start] + '无。\n\n' + text[exception_end:]
        text = text.replace('**需要用户决定的事项**：见 2.1 的 1 条。', '**无需用户决定**。')
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)

    def test_fence_mask_preserves_positions_and_original_section_content(self):
        example = ('## 3. 设计\r\n### 3.1 结构\r\n```text\r\n'
                   '## 4. 伪章节\r\n### 3.2 伪子节\r\n```\r\n'
                   '### 3.2 决策\r\n真实内容\r\n## 4. 任务\r\n')
        masked = lint.mask_structure(example)
        self.assertEqual(len(masked), len(example))
        self.assertEqual(lint.mask_structure(masked), masked)
        record = '#### 示例\n- 命令：`run`\n```text\n伪续行\n```\n  真实续行\n'
        self.assertEqual(lint.record_rows(record, ('命令',)), [['`run`\n真实续行']])
        self.assertEqual([i for i, char in enumerate(masked) if char in '\r\n'],
                         [i for i, char in enumerate(example) if char in '\r\n'])
        sections = lint.split_sections(example)
        self.assertEqual(set(sections), {3, 4})
        self.assertIn('## 4. 伪章节', sections[3])
        subs = lint.split_subsections(sections[3])
        self.assertIn('### 3.2 伪子节', subs['3.1'])
        self.assertEqual(subs['3.2'].strip(), '真实内容')

    def test_fence_delimiters_and_indentation_boundaries(self):
        for fence in ('```', '````', '~~~', '~~~~'):
            for indent in range(4):
                with self.subTest(fence=fence, indent=indent):
                    prefix = ' ' * indent
                    shorter = fence[:-1]
                    other = '~' * len(fence) if fence[0] == '`' else '`' * len(fence)
                    source = (prefix + fence + 'text\n## 8. 隐藏\n' + shorter + '\n'
                              '## 7. 仍隐藏\n' + other + '\n## 6. 仍隐藏\n'
                              + prefix + fence + fence[0] + ' \t\n## 1. 正文\n')
                    self.assertEqual(set(lint.split_sections(source)), {1})
        for invalid in ('    ```text', '\t```text', '``text', '```bad`info'):
            with self.subTest(invalid=invalid):
                self.assertIn(1, lint.split_sections(invalid + '\n## 1. 正文\n'))
        for invalid_close in ('    ```', '``` trailing', '\t```'):
            with self.subTest(invalid_close=invalid_close):
                self.assertEqual(lint.split_sections('```\n' + invalid_close + '\n## 1. 隐藏\n'), {})
        self.assertEqual(lint.mask_structure('~~~\n代码\n~~~'), '   \n  \n   ')
        self.assertEqual(lint.split_sections('```\n## 1. 未闭合\n'), {})

    def test_comment_fences_do_not_change_body_fence_state(self):
        source = ('<!--\n```text\n## 9. 注释\n-->\n'
                  '## 1. 正文\n```text\n<!--\n```\n## 2. 正文\n')
        self.assertEqual(set(lint.split_sections(source)), {1, 2})
        inline = '<!-- ``` -->\n## 1. 正文\n'
        self.assertEqual(set(lint.split_sections(inline)), {1})
        closed = '<!--\n~~~\n-->\n~~~text\n## 9. 代码\n~~~\n## 1. 正文\n'
        self.assertEqual(set(lint.split_sections(closed)), {1})

    def test_explanatory_diagrams_are_optional_and_may_repeat(self):
        diagram = '\n```mermaid\nflowchart LR\n  输入 --> 报告\n```\n'
        for fixed_fields in (False, True):
            for count in (0, 1, 3):
                with self.subTest(fixed_fields=fixed_fields, count=count):
                    text = self.new_format() if fixed_fields else self.ready()
                    text = text.replace('### 3.2 决策', diagram * count + '\n### 3.2 决策')
                    code, output = self.run_plan(text)
                    self.assertEqual(code, 0, output)

    def test_fenced_headings_do_not_replace_real_sections_or_subsections(self):
        fake = ('\n```text\n## 4. 伪任务章节\n### 3.3 伪影响文件\n'
                '#### 伪记录\n- 文件：`fake.py`\n- 操作：新建\n- 职责：说明\n```\n')
        for fixed_fields in (False, True):
            text = self.new_format() if fixed_fields else self.ready()
            text = text.replace('### 3.2 决策', fake + '\n### 3.2 决策')
            code, output = self.run_plan(text)
            self.assertEqual(code, 0, output)
            self.assert_rejected(text.replace('## 4. 任务', '任务正文'), 'L02')
            self.assert_rejected(text.replace('### 3.3 影响文件', '影响文件正文'), 'L08')

    def test_directory_trees_before_between_and_after_file_records(self):
        tree = ('\n~~~text\nproject/\n├── lib/report.dart\n└── test/report_test.dart\n'
                '#### 伪文件\n- 文件：`fake.py`\n- 操作：新建\n- 职责：说明\n'
                '| 文件 | 操作 | 职责 |\n|---|---|---|\n| `table.py` | 新建 | 说明 |\n~~~\n')
        for fixed_fields in (False, True):
            text = self.new_format() if fixed_fields else self.ready()
            subsection = lint.split_subsections(lint.split_sections(text)[3])['3.3']
            middle = subsection.index('#### 记录2' if fixed_fields else '| `test/report_test.dart`')
            for position in (0, middle, len(subsection)):
                with self.subTest(fixed_fields=fixed_fields, position=position):
                    replacement = subsection[:position] + tree + subsection[position:]
                    changed = text.replace(subsection, replacement)
                    code, output = self.run_plan(changed)
                    self.assertEqual(code, 0, output)
                    self.assertEqual(lint.design_files(lint.split_sections(changed)[3]),
                                     {'lib/report.dart', 'test/report_test.dart'})

    def test_fenced_records_cannot_supply_missing_inventory_or_fields(self):
        text = self.new_format()
        subsection = lint.split_subsections(lint.split_sections(text)[3])['3.3']
        for content in ('```text\n' + subsection + '\n```\n',
                        subsection.replace('- 文件：`lib/report.dart`',
                                           '```text\n- 文件：`lib/report.dart`\n```')):
            with self.subTest(content=content):
                self.assert_rejected(text.replace(subsection, content), 'L05')
        old = self.ready()
        table = lint.split_subsections(lint.split_sections(old)[3])['3.3']
        self.assert_rejected(old.replace(table, '~~~text\n' + table + '\n~~~\n'), 'L05')

    def test_fenced_task_examples_and_fields_are_not_tasks(self):
        text = self.new_format()
        fake = ('\n```text\n- [ ] **T99** 说明性任务\n'
                '  - 改动：`fake.py`\n  - 验证：`fake`\n'
                '  - 覆盖：R99\n  - 依赖：T99\n```\n')
        for marker in ('- [ ] **T1**', '- [ ] **T2**', '## 5.'):
            with self.subTest(marker=marker):
                changed = text.replace(marker, fake + '\n' + marker, 1)
                code, output = self.run_plan(changed)
                self.assertEqual(code, 0, output)
                self.assertEqual([tid for tid, _ in lint.task_blocks(lint.split_sections(changed)[4])], [1, 2])
        section = lint.split_sections(text)[4]
        self.assert_rejected(text.replace(section, '\n~~~text\n' + section + '\n~~~\n'), 'L05')
        missing = text.replace('  - 覆盖：R1', '```text\n  - 覆盖：R1\n```', 1)
        self.assert_rejected(missing, 'L05')

    def test_fenced_coverage_and_risk_records_do_not_count(self):
        for number, rule in ((5, 'L06'), (6, 'L08')):
            text = self.new_format()
            section = lint.split_sections(text)[number]
            self.assert_rejected(text.replace(section, '\n```text\n' + section + '\n```\n'), rule)

    def test_fenced_follow_examples_do_not_override_real_constraint_format(self):
        text = self.ready().replace('### 2.2 Agent 遵循的既有规范',
            '### 2.2 Agent 遵循的既有规范\n\n```text\n'
            '#### 示例\n- 出处：missing.md\n- 条款：FAKE-01\n- 要求：说明\n```')
        code, output = self.run_plan(text)
        self.assertEqual(code, 0, output)

    def test_draft_fenced_design_is_still_rejected(self):
        original = (DRAFT / 'plan.md').read_text(encoding='utf-8')
        for number in range(3, 7):
            with self.subTest(number=number):
                marker = '## %d.' % number
                start = original.index('\n', original.index(marker))
                text = (original[:start] + '\n```mermaid\nflowchart LR\nA --> B\n```\n'
                        + original[start:])
                code, output = self.run_plan(text, DRAFT)
                self.assertEqual(code, 1, output)
                self.assertIn('FAIL  L02', output)

    def test_fenced_vague_words_are_still_rejected(self):
        for word in lint.VAGUE_WORDS:
            with self.subTest(word=word):
                text = self.ready().replace('### 3.2 决策',
                    '```text\n%s\n```\n\n### 3.2 决策' % word)
                self.assert_rejected(text, 'L07')

    def test_spec_examples_do_not_add_requirements_or_pending_questions(self):
        spec = (READY / 'spec.md').read_text(encoding='utf-8')
        spec = spec.replace('## 5.', '```text\n- **R99** 示例\n```\n\n## 5.')
        spec += '\n~~~text\n1. 示例问题\n~~~\n'
        code, output = self.run_plan(spec_text=spec)
        self.assertEqual(code, 0, output)
        missing = spec.replace('- [ ] **R1** 跑一次导入命令，同目录下写出 `report.tsv`。',
                               '```text\n- [ ] **R1** 跑一次导入命令，同目录下写出 `report.tsv`。\n```')
        code, output = self.run_plan(spec_text=missing)
        self.assertEqual(code, 1, output)
        self.assertIn('FAIL  L11', output)
        pending = spec + '\n1. 真实待决问题\n'
        code, output = self.run_plan(spec_text=pending)
        self.assertEqual(code, 1, output)
        self.assertIn('FAIL  L09', output)

    def test_forward_dependency(self):
        self.assert_rejected(self.ready().replace("  - 依赖：—", "  - 依赖：T2"), "L05")


if __name__ == "__main__":
    unittest.main(verbosity=2)
