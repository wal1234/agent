# 生产缺陷神探 一键部署指南

> 配套脚本：[`deploy.sh`](./deploy.sh)（幂等版本，2026-06）
>
> 本文档只覆盖**生产部署**。本地开发请看 [`README.md`](./README.md)。

---

## 一、前置条件

| 项 | 要求 |
|---|---|
| 系统 | Ubuntu 20.04+ / Debian 10+ / CentOS 7+ / OpenCloudOS 9+ / TencentOS |
| 用户 | root（脚本带 `sudo` 跑也行） |
| 端口 | 安全组 / 云防火墙放行 **80** |
| 网络 | 能访问 PyPI（默认走清华源 `https://pypi.tuna.tsinghua.edu.cn/simple`） |
| LLM Key | `ARK_API_KEY`（推荐，火山引擎方舟）/ `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` 三选一；都没有也能起来，但 LLM 解读会走降级路径 |

---

## 二、一键部署

### 2.1 首次部署

```bash
# 拉代码
git clone <你的仓库地址> /mnt/d/AI/zhinengtest
cd /mnt/d/AI/zhinengtest

# 一键部署（不带 Key，脚本会生成 /etc/llm-app.env 模板）
sudo bash deploy.sh

# 填入 Key
sudo vim /etc/llm-app.env
#   把 # ARK_API_KEY=ak-xxx 那行去掉注释并填上真实 Key
sudo systemctl restart llm-app
```

脚本自动完成：

1. 安装系统依赖（`git python3 nginx curl`）
2. **`git pull` 同步最新代码**（避免跑旧代码导致 import / 签名报错）
3. 创建 venv 并装 `requirements.txt`（清华源）
4. 写入 `systemd` 主 unit `/etc/systemd/system/llm-app.service`，**通过 `EnvironmentFile=-/etc/llm-app.env` 读 Key**
5. 缺失时生成 `/etc/llm-app.env` 空模板（`chmod 600`）；存在则**保留不覆盖**
6. 配置 Nginx 反代到 `127.0.0.1:8000`
7. 放行防火墙 80/443（`ufw` / `firewalld` / `iptables` 三选一自动适配）
8. **`curl /health` 健康探测**（最多等 30 秒），证明 HTTP 真的通

最后看到 `==================== 部署成功 ====================` 即完成；浏览器打开 `http://<服务器公网IP>` 即可访问。

> ⚠️ 首次部署 Key 模板被写入但仍是注释行，应用会以 LLM 降级模式起来。**填 Key 并重启**后才进入完整能力模式。

### 2.2 可选环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `APP_PORT` | `8000` | 应用监听端口（Nginx 反代会同步指向） |
| `APP_HOME` | 脚本所在目录 | 项目根 |
| `SKIP_PULL` | `0` | 设为 `1` 跳过 `git pull`，本地调试用 |
| `PIP_INDEX` | 清华源 | 自定义 PyPI 镜像 |

```bash
# 例：换端口 + 跳过拉代码
sudo APP_PORT=9000 SKIP_PULL=1 bash deploy.sh
```

> **不再支持** `ARK_API_KEY=... bash deploy.sh` 这种"启动时注入"的姿势。Key 现在统一在 `/etc/llm-app.env` 维护，`deploy.sh` 不会读取也不会覆盖它，保证多次部署不会丢 Key。

---

## 三、运维操作

### 3.1 日常

```bash
# 查实时日志
journalctl -u llm-app -f

# 重启 / 停止 / 启动
systemctl restart llm-app
systemctl stop    llm-app
systemctl start   llm-app

# 查看状态
systemctl status llm-app
```

### 3.2 更新代码

```bash
cd /mnt/d/AI/zhinengtest
sudo bash deploy.sh           # 全套幂等：拉代码 + 装依赖 + 重启（不动 /etc/llm-app.env）
sudo SKIP_PULL=1 bash deploy.sh   # 仅重启，不拉代码
```

### 3.3 修改 / 轮换 LLM Key

只动 `/etc/llm-app.env`：

```bash
sudo vim /etc/llm-app.env
# 例：
#   ARK_API_KEY=ak-新Key
sudo systemctl restart llm-app
```

校验生效（注意：systemd `show` 不显示 `EnvironmentFile` 注入的变量，要看进程实际环境）：

```bash
sudo cat /proc/$(systemctl show -p MainPID --value llm-app)/environ \
    | tr '\0' '\n' | grep API_KEY
# 期望：ARK_API_KEY=...
```

### 3.4 切换 LLM Provider / 模型

`config/config.yaml` 是**单一事实来源**——改 `provider` / `model` / `base_url` 即可，**不要硬编码到分析器里**：

```yaml
llm:
  provider: volcengine    # 或 openai / anthropic
  model: glm-5.1
  # base_url 留空时火山引擎自动指向 https://ark.cn-beijing.volces.com/api/v3
```

切到 OpenAI 时：

```bash
# 1) 改 config.yaml 的 provider/model
# 2) /etc/llm-app.env 追加 OPENAI_API_KEY=sk-xxx
sudo systemctl restart llm-app
```

---

## 四、目录与服务对应关系

```
/mnt/d/AI/zhinengtest/                          ← APP_HOME
├── deploy.sh                                   ← 一键部署脚本
├── main.py                                     ← CLI + serve 入口
├── config/config.yaml                          ← LLM provider / 脱敏 / 知识库 配置
├── data/knowledge_base/defects.jsonl           ← 知识库（一行一缺陷）
└── venv/                                       ← Python 虚拟环境

/etc/llm-app.env                                ← LLM Key（chmod 600，脚本不覆盖）
/etc/systemd/system/
└── llm-app.service                             ← 主 unit（脚本管理，勿手改）

/etc/nginx/conf.d/llm-app.conf                  ← CentOS/OpenCloudOS 风格
/etc/nginx/sites-available/llm-app              ← Ubuntu/Debian 风格
```

---

## 五、常见问题排查

| 现象 | 排查 |
|---|---|
| `TypeError: DedupAnalyzer.__init__() missing 2 required positional arguments` | 跑了旧代码 → `cd $APP_HOME && sudo bash deploy.sh`（自动 git pull） |
| 启动日志看到 `LLM API key is not configured` | `/etc/llm-app.env` 还是模板（全是注释行）。按 §3.3 填入 Key 后 `systemctl restart llm-app` |
| 改了 Key 没生效 | 是否 `systemctl restart`？`EnvironmentFile` 只在启动时读取，不会热加载 |
| `curl 127.0.0.1:8000/health` 通但公网访问不了 | 安全组 / 云控制台未放行 80；`nginx -t && systemctl status nginx` |
| `nginx: [emerg] host not found` | `/etc/nginx/conf.d/llm-app.conf` 与 `/etc/nginx/sites-enabled/` 重复，删一个 |
| `ModuleNotFoundError` | venv 没建好或 `requirements.txt` 装失败。`source venv/bin/activate && pip install -r requirements.txt` 手工跑一次 |
| 服务一直 restart loop | `journalctl -u llm-app -n 100 --no-pager` 看堆栈；多半是 import 链 / config 文件缺失 |
| 见到旧版 `/etc/systemd/system/llm-app.service.d/override.conf` | 早期版本残留。新版 `deploy.sh` 启动时会提示，按提示 `sudo rm` 即可 |

---

## 六、卸载

```bash
sudo systemctl disable --now llm-app
sudo rm -f  /etc/systemd/system/llm-app.service
sudo rm -rf /etc/systemd/system/llm-app.service.d   # 旧版残留（如有）
sudo rm -f  /etc/llm-app.env
sudo rm -f  /etc/nginx/conf.d/llm-app.conf \
            /etc/nginx/sites-available/llm-app \
            /etc/nginx/sites-enabled/llm-app
sudo systemctl daemon-reload
sudo systemctl reload nginx
# 项目目录自行决定是否删除
```

---

## 七、设计取舍记录

> 每条都对应实际踩过的坑，改之前先理解原因。

- **Key 走独立 `EnvironmentFile=/etc/llm-app.env` 而不是命令行 / 主 unit / override.conf**：
  - 写主 unit 里：每次 `deploy.sh` 都会覆盖丢 Key
  - `ARK_API_KEY=... bash deploy.sh`：要求每次部署人记得带 Key，容易漏
  - `override.conf`：能用，但 Key 与单元配置混在一起，轮换时容易误碰其他配置
  - **`/etc/llm-app.env`**：脚本不读不写、只在缺失时给空模板；用户独立维护一份，多次部署绝不丢 Key
- **`deploy.sh` 默认 `git pull`**：之前出过"服务器跑旧代码 → `DedupAnalyzer()` TypeError"的事故，自动同步避免再犯。本地调试用 `SKIP_PULL=1`。
- **健康探测用 `curl /health` 而不是 `systemctl is-active`**：`is-active` 只证明进程在；曾出现 import 失败、进程在 restart loop 但被误判为 active 的情况。
- **`EnvironmentFile=-` 前缀的 `-`**：让 systemd 在文件缺失时不报错启动，配合"先生成模板再让用户填"的流程。
- **不引入 `gunicorn` / 多 worker**：`main.py serve` 内部已用 `uvicorn`，单进程足够当前数据量（< 200 条缺陷）。多 worker 会带来知识库 JSONL 写并发问题，得不偿失。
- **未引入 PostgreSQL / 向量数据库**：当前 JSONL + Jaccard 满足需求；按 `CLAUDE.md` 所述，PG 是 M7+ 升级 Python 之后的事。
