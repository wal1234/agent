"""生产缺陷神探 - 智能体主入口（V1 P0+P1+P2 + V2 服务化门面）

对外暴露统一的分析能力 API，内部维护分析器编排：
- P0：quality / cluster / trend
- P1：rca / governance
- P2：responsibility / responsibility_batch / dedup / kb_*
- V2：analyze（并行批量编排，给 FastAPI 用）
"""
from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from .analyzers import (
    ClusterAnalyzer,
    DedupAnalyzer,
    GovernanceAnalyzer,
    KBAnalyzer,
    QualityAnalyzer,
    RCAAnalyzer,
    ResponsibilityAnalyzer,
    TrendAnalyzer,
)
from .models import Defect
from .utils import LLMClient, Sanitizer
from .utils.llm_client import load_llm_config

logger = logging.getLogger(__name__)

# 项目根锚定（src/agent.py → 上溯一级）；优先环境变量 DEFECT_HUNTER_HOME
PROJECT_ROOT = Path(os.environ.get("DEFECT_HUNTER_HOME") or
                     Path(__file__).resolve().parent.parent)
DEFAULT_CONFIG_PATH = str(PROJECT_ROOT / "config" / "config.yaml")
DEFAULT_KB_PATH = str(PROJECT_ROOT / "data" / "knowledge_base" / "defects.jsonl")


class DefectHunterAgent:
    """生产缺陷神探智能体"""

    def __init__(self, config_path: Optional[str] = None):
        # 允许通过环境变量 DEFECT_HUNTER_CONFIG 指定配置；都为 None 则用默认根路径
        config_path = (config_path
                        or os.environ.get("DEFECT_HUNTER_CONFIG")
                        or DEFAULT_CONFIG_PATH)
        self.config_path = config_path
        self.config = self._load_config(config_path)

        # 基础组件
        llm_cfg = load_llm_config(config_path)
        self.llm = LLMClient(**llm_cfg) if llm_cfg else LLMClient()
        self.sanitizer = Sanitizer.from_config(self.config)

        kb_cfg = self.config.get("knowledge_base", {})
        kb_path = kb_cfg.get("path") or DEFAULT_KB_PATH
        # 相对路径锚定到项目根
        if not os.path.isabs(kb_path):
            kb_path = str(PROJECT_ROOT / kb_path)
        kb_threshold = kb_cfg.get("similarity_threshold", 0.3)
        logger.info("DefectHunterAgent: config=%s kb=%s", config_path, kb_path)

        # ===== P0 分析器 =====
        self.quality_analyzer = QualityAnalyzer()
        self.cluster_analyzer = ClusterAnalyzer(self.llm, self.sanitizer)
        self.trend_analyzer = TrendAnalyzer(self.llm, self.sanitizer)

        # ===== P1 分析器 =====
        self.rca_analyzer = RCAAnalyzer(self.llm, self.sanitizer)
        self.governance_analyzer = GovernanceAnalyzer(self.llm, self.sanitizer)

        # ===== P2 分析器 =====
        self.responsibility_analyzer = ResponsibilityAnalyzer(self.llm, self.sanitizer)
        self.dedup_analyzer = DedupAnalyzer(
            self.llm, self.sanitizer,
            kb_path=kb_path, similarity_threshold=kb_threshold,
        )
        self.kb_analyzer = KBAnalyzer(
            self.llm, self.sanitizer,
            kb_path=kb_path, similarity_threshold=kb_threshold,
        )

        # 给 src/api/app.py 等外部代码使用：分析器列表（计数 / 并行编排）
        self.analyzers = [
            self.quality_analyzer,
            self.cluster_analyzer,
            self.trend_analyzer,
            self.rca_analyzer,
            self.governance_analyzer,
            self.responsibility_analyzer,
            self.dedup_analyzer,
            self.kb_analyzer,
        ]

    # ---------- 配置 ----------
    @staticmethod
    def _load_config(path: str) -> dict:
        cfg_path = Path(path)
        if not cfg_path.exists():
            logger.warning("Config %s 不存在，使用空配置", path)
            return {}
        with cfg_path.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    # ============ P0 能力 ============
    def quality(self, defects: List[Defect]) -> Dict[str, Any]:
        return self.quality_analyzer.analyze(defects)

    def cluster(self, defects: List[Defect]) -> str:
        return self.cluster_analyzer.analyze(defects)

    def trend(self, defects: List[Defect], period: str = "") -> str:
        return self.trend_analyzer.analyze(defects, period=period)

    # ============ P1 能力 ============
    def rca(self, defect: Optional[Defect] = None, raw_log: str = "") -> str:
        return self.rca_analyzer.analyze(defect=defect, raw_log=raw_log)

    def governance(self, defects: List[Defect],
                   pattern_id: Optional[str] = None) -> str:
        return self.governance_analyzer.analyze(defects, pattern_id=pattern_id)

    # ============ P2 能力 ============
    def responsibility(self, defect: Defect, context: str = "") -> str:
        """单条责任界定"""
        return self.responsibility_analyzer.analyze(defect, context)

    def responsibility_batch(self, defects: List[Defect]) -> str:
        """批量责任画像"""
        return self.responsibility_analyzer.analyze_batch(defects)

    def dedup(self, new_defect: Defect, top_k: int = 3) -> str:
        return self.dedup_analyzer.analyze(new_defect, top_k=top_k)

    def add_to_kb(self, defect: Defect) -> None:
        self.dedup_analyzer.append_kb(defect)

    # ===== P2: 知识库批量分析 =====
    def kb_import(self, defects: List[Defect]) -> Dict[str, Any]:
        return self.kb_analyzer.import_batch(defects)

    def kb_profile(self) -> str:
        return self.kb_analyzer.profile()

    def kb_cross_check(self, defects: List[Defect]) -> Dict[str, Any]:
        return self.kb_analyzer.cross_check(defects)

    def kb_cross_check_report(self, defects: List[Defect]) -> str:
        return self.kb_analyzer.cross_check_report(defects)

    def kb_historical_patterns(self) -> str:
        return self.kb_analyzer.historical_patterns()

    # ============ V2: 并行批量编排（给 API 用）============
    def analyze(self, defects: List[Defect]) -> Dict[str, Any]:
        """并行执行各 P0 / P1 分析器，容错隔离

        :return: {"defect_count", "analyzers_run", "analyzers_failed", "results"}
        """
        results: Dict[str, Any] = {
            "defect_count": len(defects),
            "analyzers_run": 0,
            "analyzers_failed": 0,
            "results": {},
        }
        if not defects:
            logger.warning("No defects to analyze")
            return results

        # 仅并行单参数 analyze(defects) 的分析器；
        # rca / responsibility / dedup / kb_* 入参不同，单独走专用接口。
        tasks = {
            "QualityAnalyzer":      lambda: self.quality_analyzer.analyze(defects),
            "ClusterAnalyzer":      lambda: self.cluster_analyzer.analyze(defects),
            "TrendAnalyzer":        lambda: self.trend_analyzer.analyze(defects),
            "GovernanceAnalyzer":   lambda: self.governance_analyzer.analyze(defects),
        }

        with ThreadPoolExecutor(max_workers=len(tasks)) as executor:
            futures = {executor.submit(fn): name for name, fn in tasks.items()}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    results["results"][name] = future.result()
                    results["analyzers_run"] += 1
                    logger.info("Analyzer %s completed", name)
                except Exception as e:  # noqa: BLE001
                    logger.error("Analyzer %s failed: %s", name, e, exc_info=True)
                    results["results"][name] = None
                    results["analyzers_failed"] += 1

        logger.info(
            "Analysis completed: %d success, %d failed",
            results["analyzers_run"], results["analyzers_failed"],
        )
        return results
