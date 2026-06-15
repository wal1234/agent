"""台账 xlsx → 知识库 JSONL ETL

从 2025年渠道营销中台运维台账.xlsx 中抽提高质量缺陷记录，
写入 data/knowledge_base/defects.jsonl，供 DefectHunterAgent 加载分析。

执行：
    python3 scripts/etl_xlsx_to_kb.py [--input data/xxx.xlsx] [--output data/knowledge_base/defects.jsonl] [--min-score 5]

质量打分 (0~11):
  +2 缺陷名称非空
  +2 root_cause 非空
  +1 priority 已知
  +1 module 已知
  +1 fix_method 非空
  +1 fix_status 已知
  +1 discovery_channel 已知
  +1 issue_owner 已知
  +1 dev_owner / test_owner 非空

--min-score: 默认 5（至少名称+根因+优先级+模块=6，拿到 6 分才入库）
"""
from __future__ import annotations

import json
import logging
import sys
import re
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional

try:
    import openpyxl
except ImportError:
    print("请先 pip3 install openpyxl")
    sys.exit(1)

# 将项目根加入 sys.path 以便导入 Defect 模型
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.models.defect import Defect, Priority, DefectType

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
logger = logging.getLogger("etl")

# ============== 台账中文列名 → Defect 字段名映射 ==============
HEADER_MAP = {
    "缺陷发生时间":      "occurrence_time",
    "任务编号":          "task_id",
    "缺陷名称":          "defect_name",
    "缺陷归属":          "module",
    "是否资损":          "has_loss",
    "缺陷类型":          "defect_type",
    "问题类型":          "problem_type",
    "发现渠道":          "discovery_channel",
    "优先级":            "priority",
    "缺陷产生原因":      "root_cause",
    "修复/处理方式":     "fix_method",
    "修复进度":          "fix_status",
    "缺陷修复人":        "fixer",
    "缺陷测试人":        "tester",
    "计划上线时间":      "planned_release_time",
    "涉及范围":          "scope",
    "问题归属":          "issue_owner",
    "开发：测试责任比例": "responsibility_ratio",
    "缺陷开发责任人":    "dev_owner",
    "测试责任人":        "test_owner",
    "责任归属":          "responsibility",
    "关联用户故事编号":  "story_id",
    "关联用户故事名称":  "story_name",
    "关联故事上线时间":  "story_release_time",
    "测试原因分析":      "test_cause_analysis",
    "是否实现自动化":    "is_automated",
    "自动化原因分析":    "automation_analysis",
    "产生来源":          "source",
}


def priority_from_raw(raw) -> Priority:
    """台账中优先级的可能值：高/中/低、HIGH/MEDIUM/LOW、P0~P3 等"""
    if not raw or not str(raw).strip():
        return Priority.UNKNOWN
    s = str(raw).strip().upper()
    pmap = {
        "P0": Priority.P0, "P1": Priority.P1, "P2": Priority.P2, "P3": Priority.P3,
        "高": Priority.HIGH, "中": Priority.MEDIUM, "低": Priority.LOW,
        "HIGH": Priority.HIGH, "MEDIUM": Priority.MEDIUM, "LOW": Priority.LOW,
    }
    return pmap.get(s, Priority.UNKNOWN)


def defect_type_from_raw(raw) -> DefectType:
    if not raw or not str(raw).strip():
        return DefectType.UNKNOWN
    s = str(raw).strip()
    if "代码" in s or "CODE" in s.upper():
        return DefectType.CODE_ISSUE
    if "设计" in s or "DESIGN" in s.upper():
        return DefectType.DESIGN_ISSUE
    if "需求" in s or "REQUIREMENT" in s.upper():
        return DefectType.REQUIREMENT_ISSUE
    return DefectType.UNKNOWN


# 缺陷归属（module）标准化映射
MODULE_MAP = {
    "科技缺陷": "科技缺陷",
    "科技优化": "科技优化",
    "业务缺陷": "业务缺陷",
    "业务优化": "业务优化",
    "安全漏洞": "安全漏洞",
}


def normalize_module(raw) -> str:
    if not raw or not str(raw).strip():
        return "UNKNOWN"
    s = str(raw).strip()
    return MODULE_MAP.get(s, s)


def normalize_fix_status(raw) -> Optional[str]:
    if not raw or not str(raw).strip():
        return None
    s = str(raw).strip()
    known = {"已投产", "修复中", "确认上线", "待优化", "待修复"}
    for k in known:
        if k in s:
            return k
    return s


def normalize_bool_field(raw) -> Optional[bool]:
    if raw is None:
        return None
    s = str(raw).strip()
    if s in ("是", "Y", "y", "1", "true", "True", "YES", "yes"):
        return True
    if s in ("否", "N", "n", "0", "false", "False", "NO", "no"):
        return False
    return None


def format_time(raw) -> Optional[str]:
    """统一时间格式为 YYYY-MM-DD 字符串"""
    if raw is None:
        return None
    if isinstance(raw, str) and raw.strip():
        s = raw.strip()
        if re.match(r"\d{4}-\d{2}-\d{2}", s):
            return s
        try:
            from datetime import datetime
            return datetime.strptime(s[:10], "%Y/%m/%d").strftime("%Y-%m-%d")
        except (ValueError, IndexError):
            return s
    if hasattr(raw, "strftime"):
        return raw.strftime("%Y-%m-%d")
    return str(raw).strip() or None


def quality_score(d: Defect) -> int:
    """缺陷信息完整度打分 (0~11)"""
    score = 0
    if d.defect_name and d.defect_name.strip():
        score += 2
    if d.root_cause and d.root_cause.strip():
        score += 2
    if d.priority != Priority.UNKNOWN:
        score += 1
    if d.module and d.module != "UNKNOWN":
        score += 1
    if d.fix_method and d.fix_method.strip():
        score += 1
    if d.fix_status:
        score += 1
    if d.discovery_channel and d.discovery_channel.strip():
        score += 1
    if d.issue_owner and d.issue_owner.strip():
        score += 1
    if d.dev_owner or d.test_owner:
        score += 1
    return score


def generate_defect_id(row_idx: int, task_id: Optional[str], occurrence_time: Optional[str]) -> str:
    """生成缺陷 ID：优先用任务编号，否则按 BUG-000 序号"""
    if task_id and str(task_id).strip():
        tid = re.sub(r"[^A-Za-z0-9_-]", "", str(task_id).strip())
        if tid:
            return tid
    time_prefix = ""
    if occurrence_time:
        try:
            if hasattr(occurrence_time, "strftime"):
                time_prefix = occurrence_time.strftime("%m")
            else:
                time_prefix = str(occurrence_time)[5:7]
        except Exception:
            pass
    return f"BUG-{time_prefix}-{row_idx:04d}"


def extract_defects(xlsx_path: str | Path) -> List[Defect]:
    """从 xlsx 读取台账并生成 Defect 列表（含低分记录，暂不过滤）"""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    ws = wb[wb.sheetnames[0]]

    # 读表头（第 1 行）→ 列索引映射
    header_row = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
    col_map: dict[str, int] = {}
    for i, h in enumerate(header_row):
        if h and str(h).strip() in HEADER_MAP:
            col_map[str(h).strip()] = i  # 0-based

    logger.info("映射了 %d/28 列: %s", len(col_map), sorted(col_map.keys()))

    defects: List[Defect] = []
    for r in range(2, ws.max_row + 1):  # 第 2 行起数据
        row_data = {
            HEADER_MAP[ch]: ws.cell(row=r, column=ci + 1).value
            for ch, ci in col_map.items()
        }

        d = Defect(
            id=generate_defect_id(
                r - 1,
                row_data.get("task_id"),
                row_data.get("occurrence_time"),
            ),
            original_index=r - 1,
            occurrence_time=format_time(row_data.get("occurrence_time")),
            task_id=str(row_data.get("task_id") or ""),
            defect_name=str(row_data.get("defect_name") or "").strip() or None,
            module=normalize_module(row_data.get("module")),
            has_loss=normalize_bool_field(row_data.get("has_loss")),
            defect_type=defect_type_from_raw(row_data.get("defect_type")),
            problem_type=str(row_data.get("problem_type") or "").strip() or None,
            discovery_channel=str(row_data.get("discovery_channel") or "").strip() or None,
            priority=priority_from_raw(row_data.get("priority")),
            root_cause=str(row_data.get("root_cause") or "").strip() or None,
            fix_method=str(row_data.get("fix_method") or "").strip() or None,
            fix_status=normalize_fix_status(row_data.get("fix_status")),
            fixer=str(row_data.get("fixer") or "").strip() or None,
            tester=str(row_data.get("tester") or "").strip() or None,
            planned_release_time=format_time(row_data.get("planned_release_time")),
            scope=str(row_data.get("scope") or "").strip() or None,
            issue_owner=str(row_data.get("issue_owner") or "").strip() or None,
            responsibility_ratio=str(row_data.get("responsibility_ratio") or "").strip() or None,
            dev_owner=str(row_data.get("dev_owner") or "").strip() or None,
            test_owner=str(row_data.get("test_owner") or "").strip() or None,
            responsibility=str(row_data.get("responsibility") or "").strip() or None,
            story_id=str(row_data.get("story_id") or "").strip() or None,
            story_name=str(row_data.get("story_name") or "").strip() or None,
            story_release_time=format_time(row_data.get("story_release_time")),
            test_cause_analysis=str(row_data.get("test_cause_analysis") or "").strip() or None,
            is_automated=normalize_bool_field(row_data.get("is_automated")),
            automation_analysis=str(row_data.get("automation_analysis") or "").strip() or None,
            source=str(row_data.get("source") or "").strip() or None,
        )
        defects.append(d)

    wb.close()
    return defects


def print_report(total: int, high_quality: list, min_score: int) -> None:
    """打印质量分分布"""
    hq_ids = {d.id for d in high_quality}
    scores = {}
    for d in high_quality:
        scores[d.id] = quality_score(d)

    logger.info("=" * 60)
    logger.info("xlsx ETL 报告")
    logger.info("=" * 60)
    logger.info("台账总行数:        %d", total)
    logger.info("高质量入库 (>=%d分): %d", min_score, len(high_quality))
    logger.info("过滤掉:            %d", total - len(high_quality))

    # 质量分分布
    score_dist = {}
    for d in high_quality:
        s = quality_score(d)
        score_dist[s] = score_dist.get(s, 0) + 1
    logger.info("质量分分布（入库数据）: %s", dict(sorted(score_dist.items())))

    # 模块分布
    modules = {}
    for d in high_quality:
        modules[d.module] = modules.get(d.module, 0) + 1
    logger.info("模块分布:           %s", dict(sorted(modules.items())))

    # 优先级分布
    prios = {}
    for d in high_quality:
        p = d.priority.value
        prios[p] = prios.get(p, 0) + 1
    logger.info("优先级分布:         %s", dict(sorted(prios.items())))


def main():
    import argparse

    parser = argparse.ArgumentParser(description="台账 xlsx → 知识库 JSONL ETL")
    parser.add_argument("--input", default=str(PROJECT_ROOT / "data" / "2025年渠道营销中台运维台账.xlsx"),
                        help="输入 xlsx 路径")
    parser.add_argument("--output", default=str(PROJECT_ROOT / "data" / "knowledge_base" / "defects.jsonl"),
                        help="输出 JSONL 路径")
    parser.add_argument("--min-score", type=int, default=5,
                        help="最低质量分（默认 5，至少名称+根因+优先级+模块）")
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    min_score = args.min_score

    if not input_path.exists():
        logger.error("输入文件不存在: %s", input_path)
        sys.exit(1)

    # 读取全部行
    all_defects = extract_defects(input_path)
    total = len(all_defects)
    logger.info("读取台账 %d 行（含低质量）", total)

    # 按质量分过滤
    high_quality = [d for d in all_defects if quality_score(d) >= min_score]

    # 按 occurrence_time 排序
    high_quality.sort(key=lambda d: d.occurrence_time or "")

    # 打印报告
    print_report(total, high_quality, min_score)

    # 写 JSONL
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        for d in high_quality:
            f.write(json.dumps(d.to_dict(), ensure_ascii=False) + "\n")

    logger.info("写入 %s → %d 条", output_path, len(high_quality))


if __name__ == "__main__":
    main()