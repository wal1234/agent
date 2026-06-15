# 生产缺陷神探 智能体使用文档
> 版本：V1.0 | 更新日期：2026-06-15 | 部署环境：云服务器生产环境

---

## 一、概述
生产缺陷神探是基于LLM的生产缺陷智能分析工具，提供缺陷数据质量检测、聚类分析、趋势分析、根因分析、重复缺陷排查、知识库管理等核心能力，支持CLI命令行和HTTP API两种使用方式。

## 二、环境说明
### 2.1 生产环境访问信息
| 项 | 值 |
|---|---|
| 公网访问地址 | `http://106.54.199.229` |
| API在线文档 | `http://106.54.199.229/docs` |
| 健康检查接口 | `http://106.54.199.229/health` |
| 配置文件路径 | `/mnt/d/AI/zhinengtest/config/config.yaml` |
| LLM密钥配置 | `/etc/llm-app.env` |

### 2.2 前置条件
1. 云服务器安全组已放行80端口
2. 已在`/etc/llm-app.env`中配置有效LLM API密钥（ARK/OpenAI/Anthropic三选一）
3. 服务状态正常：执行`systemctl status llm-app`显示`active (running)`

---

## 三、使用方式
### 3.1 CLI命令行使用
登录云服务器后进入项目目录：
```bash
cd /mnt/d/AI/zhinengtest
source venv/bin/activate
```

#### 核心命令列表
| 命令 | 功能 | 示例 |
|---|---|---|
| `python main.py quality` | 缺陷数据质量分析 | `python main.py quality --file data/taizhang.json --output reports/quality.md` |
| `python main.py cluster` | 缺陷聚类分析 | `python main.py cluster --file data/taizhang.json --output reports/cluster.md` |
| `python main.py trend` | 缺陷趋势与帕累托分析 | `python main.py trend --file data/taizhang.json --period "2025年" --output reports/trend.md` |
| `python main.py analyze` | 一键执行质量+聚类+趋势分析 | `python main.py analyze --file data/taizhang.json --output-dir reports/` |
| `python main.py rca` | 单条缺陷根因分析 | `python main.py rca --text "NullPointerException at com.example.service.UserService.getUser(UserService.java:123)" --output reports/rca.md` |
| `python main.py dedup` | 缺陷重复排查 | `python main.py dedup --file data/new_defects.json --id DEF-001 --output reports/dedup.md` |
| `python main.py governance` | 专项治理报告生成 | `python main.py governance --file data/taizhang.json --output reports/governance.md` |
| `python main.py responsibility` | 缺陷责任界定 | `python main.py responsibility --file data/taizhang.json --id DEF-001 --output reports/responsibility.md` |

### 3.2 HTTP API使用
所有API均支持JSON格式请求，返回JSON/Markdown格式结果，可直接通过在线文档`http://<服务器公网IP>/docs`调试。

#### 核心接口列表
| 接口 | 方法 | 功能 |
|---|---|---|
| `/health` | GET | 服务健康检查 |
| `/api/v1/quality` | POST | 数据质量分析 |
| `/api/v1/cluster` | POST | 缺陷聚类分析 |
| `/api/v1/trend` | POST | 趋势分析 |
| `/api/v1/rca` | POST | 根因分析 |
| `/api/v1/dedup` | POST | 重复缺陷排查 |
| `/api/v1/governance` | POST | 专项治理报告生成 |
| `/api/v1/kb/import` | POST | 批量导入缺陷到知识库 |
| `/api/v1/kb/cross-check` | POST | 新批次缺陷与知识库交叉查重 |

---

## 四、测试案例
以下测试案例可直接在生产环境执行，验证功能可用性。

### 测试案例1：健康检查
**测试目的**：验证服务是否正常运行
**测试步骤**：
1. 执行curl命令：
```bash
curl http://106.54.199.229/health
```
**预期结果**：
```json
{"status":"ok","version":"1.0.0","llm_enabled":true}
```
`llm_enabled`为`true`表示LLM密钥配置正常，为`false`表示密钥未配置，功能将降级。

---

### 测试案例2：CLI一键分析（使用测试数据）
**测试目的**：验证核心分析能力正常
**前置条件**：准备测试缺陷台账JSON文件`data/test_taizhang.json`，格式参考：
```json
[
  {
    "id": "DEF-001",
    "title": "用户登录时出现空指针异常",
    "description": "用户输入正确账号密码点击登录后，页面报500错误，日志显示NullPointerException at com.example.service.UserService.login",
    "level": "P0",
    "module": "用户中心",
    "create_time": "2025-06-01 10:00:00",
    "status": "已解决"
  },
  {
    "id": "DEF-002",
    "title": "订单支付成功后状态未更新",
    "description": "用户微信支付成功后，订单状态仍显示待支付",
    "level": "P0",
    "module": "订单中心",
    "create_time": "2025-06-02 14:30:00",
    "status": "已解决"
  },
  {
    "id": "DEF-003",
    "title": "用户登录时出现空指针异常",
    "description": "用户点击登录按钮后无响应，后台日志NullPointerException",
    "level": "P1",
    "module": "用户中心",
    "create_time": "2025-06-03 09:15:00",
    "status": "处理中"
  }
]
```
**测试步骤**：
1. 执行一键分析命令：
```bash
python main.py analyze --file data/test_taizhang.json --output-dir test_reports/
```
**预期结果**：
1. 命令执行无报错，输出类似：
```
📊 加载缺陷 3 条 (metadata: False)
[1/3] 数据质量分析...
   完整性: 100/100  污染: 0
[2/3] 缺陷聚类分析...
[3/3] 汇总与趋势分析...
🎉 全部完成！报告已输出至 test_reports/
```
2. `test_reports/`目录下生成3份报告：`01_quality.md`、`02_cluster.md`、`03_trend.md`
3. 聚类报告中DEF-001和DEF-003会被聚为同一类（都是用户登录空指针问题）

---

### 测试案例3：API根因分析
**测试目的**：验证API接口功能正常
**测试步骤**：
1. 发送POST请求到RC接口：
```bash
curl -X POST http://106.54.199.229/api/v1/rca \
  -H "Content-Type: application/json" \
  -d '{"log_text": "NullPointerException at com.example.service.UserService.getUser(UserService.java:123) 用户ID=12345，传入参数为null"}'
```
**预期结果**：
1. 返回200状态码
2. 返回内容包含根因分析、修复建议、影响范围等结构化结果

---

### 测试案例4：知识库查重
**测试目的**：验证知识库查重能力正常
**测试步骤**：
1. 先将测试数据导入知识库：
```bash
python main.py kb import --file data/test_taizhang.json
```
预期输出：`✅ 入库完成: 新增 3 条, 跳过无效 0 条, 跳过重复 0 条`
2. 新增一条相似缺陷到`data/new_defect.json`：
```json
[
  {
    "id": "DEF-004",
    "title": "用户登录时报空指针错误",
    "description": "用户输入账号密码后点击登录，后台抛出空指针异常",
    "level": "P1",
    "module": "用户中心",
    "create_time": "2025-06-15 16:00:00",
    "status": "待处理"
  }
]
```
3. 执行查重命令：
```bash
python main.py dedup --file data/new_defect.json --id DEF-004
```
**预期结果**：
返回结果中DEF-004会匹配到DEF-001和DEF-003两条相似缺陷，相似度>0.7。

---

## 五、常见问题
1. **API返回500错误**：查看服务日志`journalctl -u llm-app -f`，通常是LLM密钥配置错误或请求参数格式不对
2. **分析结果为空/质量差**：检查`/etc/llm-app.env`中密钥是否正确，LLM模型配置是否符合要求
3. **导入知识库失败**：检查JSON格式是否正确，缺陷必填字段（id、title、description）是否缺失
4. **服务无法启动**：执行`systemctl status llm-app`查看错误信息，通常是依赖未安装或配置文件格式错误

## 六、运维参考
- 查看实时日志：`journalctl -u llm-app -f`
- 重启服务：`systemctl restart llm-app`
- 更新代码：`cd /mnt/d/AI/zhinengtest && sudo bash deploy.sh`
- 更换LLM密钥：修改`/etc/llm-app.env`后执行`systemctl restart llm-app`
