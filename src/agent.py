"""
缺陷分析Agent：协调所有分析器执行完整分析流程
对外暴露统一的分析接口，内部维护分析器编排逻辑
"""
import logging
from typing import List, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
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
from .models.defect import Defect
from .utils.llm_client import LLMClient, load_llm_config

logger = logging.getLogger(__name__)

class DefectHunterAgent:
    def __init__(self):
        llm_config = load_llm_config()
        self.llm = LLMClient(**llm_config)
        # 初始化所有分析器
        self.analyzers = [
            QualityAnalyzer(),
            DedupAnalyzer(),
            ClusterAnalyzer(self.llm),
            GovernanceAnalyzer(),
            KBAnalyzer(),
            RCAAnalyzer(self.llm),
            ResponsibilityAnalyzer(),
            TrendAnalyzer(self.llm),
        ]
        self.executor = ThreadPoolExecutor(max_workers=len(self.analyzers))

    def analyze(self, defects: List[Defect]) -> Dict[str, Any]:
        """
        执行完整缺陷分析流程
        :param defects: 缺陷对象列表
        :return: 分析结果字典，包含各分析器输出
        """
        results = {
            "defect_count": len(defects),
            "analyzers_run": 0,
            "analyzers_failed": 0,
            "results": {}
        }
        if not defects:
            logger.warning("No defects to analyze")
            return results

        # 并行执行所有分析器，容错隔离
        futures = {}
        for analyzer in self.analyzers:
            future = self.executor.submit(self._run_analyzer, analyzer, defects)
            futures[future] = analyzer.__class__.__name__

        for future in as_completed(futures):
            analyzer_name = futures[future]
            try:
                result = future.result()
                results["results"][analyzer_name] = result
                results["analyzers_run"] += 1
                logger.info(f"Analyzer {analyzer_name} completed successfully")
            except Exception as e:
                logger.error(f"Analyzer {analyzer_name} failed: {str(e)}", exc_info=True)
                results["results"][analyzer_name] = None
                results["analyzers_failed"] += 1

        logger.info(f"Analysis completed, {results['analyzers_run']} success, {results['analyzers_failed']} failed")
        return results

    @staticmethod
    def _run_analyzer(analyzer, defects: List[Defect]):
        """单个分析器执行封装，统一错误处理"""
        return analyzer.analyze(defects)
