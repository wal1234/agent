#!/bin/bash
# ============================================================
# 生产缺陷神探 一键部署脚本
# 适配：Ubuntu 20.04+ / Debian 10+ / CentOS 7+ / OpenCloudOS 9+
#
# 用法：
#   sudo bash deploy.sh                    # 首次部署（不含 Key）
#   sudo APP_PORT=8000 bash deploy.sh
#
# LLM Key 由独立环境文件 /etc/llm-app.env 提供（systemd EnvironmentFile=-）。
# 首次运行如缺失，脚本会自动生成 600 权限的模板，请填入后重启服务：
#   sudo vim /etc/llm-app.env
#   sudo systemctl restart llm-app
#
# 可选环境变量：
#   APP_PORT      应用端口（默认 8000）
#   APP_HOME      项目根（默认脚本所在目录）
#   SKIP_PULL=1   跳过 git pull（默认会拉最新代码）
# ============================================================
set -euo pipefail

APP_HOME="${APP_HOME:-$(cd "$(dirname "$0")" && pwd)}"
APP_PORT="${APP_PORT:-8000}"
SERVICE_NAME="llm-app"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
ENV_FILE="/etc/llm-app.env"
PIP_INDEX="${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"

log()  { echo -e "\033[1;32m[+] $*\033[0m"; }
warn() { echo -e "\033[1;33m[!] $*\033[0m"; }
fail() { echo -e "\033[1;31m[✗] $*\033[0m"; exit 1; }

# ---------- 0. 前置检查 ----------
[ "$EUID" -eq 0 ] || fail "请用 root 执行：sudo bash deploy.sh"
[ -f "$APP_HOME/main.py" ] || fail "APP_HOME=$APP_HOME 下找不到 main.py"

[ -f /etc/os-release ] || fail "无法识别操作系统"
. /etc/os-release
log "系统：$ID $VERSION_ID    项目：$APP_HOME    端口：$APP_PORT"

# ---------- 1. 系统依赖 ----------
log "安装系统依赖"
case "$ID" in
    ubuntu|debian)
        apt-get update -y
        apt-get install -y git python3 python3-pip python3-venv nginx curl
        ;;
    opencloudos|centos|rhel|tencentos)
        if command -v dnf &>/dev/null; then
            dnf install -y git python3 python3-pip nginx curl
        else
            yum install -y git python3 python3-pip nginx curl
        fi
        ;;
    *) fail "不支持的发行版：$ID" ;;
esac

# ---------- 2. 拉取最新代码（避免再踩"跑旧代码"坑）----------
if [ -d "$APP_HOME/.git" ] && [ "${SKIP_PULL:-0}" != "1" ]; then
    log "git pull 同步最新代码"
    git -C "$APP_HOME" fetch --all --prune
    git -C "$APP_HOME" reset --hard "@{upstream}" || warn "git reset 失败，跳过"
else
    warn "跳过 git pull"
fi

# ---------- 3. Python venv + 依赖 ----------
log "选择 Python 解释器"
PYTHON_BIN=$(command -v python3.12 || command -v python3.11 \
          || command -v python3.10 || command -v python3.9  \
          || command -v python3 || command -v python || true)
[ -n "$PYTHON_BIN" ] || fail "未找到 Python"
log "使用 $PYTHON_BIN ($($PYTHON_BIN --version))"

cd "$APP_HOME"
[ -d venv ] || $PYTHON_BIN -m venv venv
# shellcheck disable=SC1091
source venv/bin/activate
pip install --upgrade pip setuptools wheel -i "$PIP_INDEX" -q
[ -f requirements.txt ] && pip install -r requirements.txt -i "$PIP_INDEX" -q || warn "无 requirements.txt"
deactivate

# ---------- 4. systemd 主 unit ----------
log "写入 systemd unit：$SERVICE_FILE"
cat > "$SERVICE_FILE" <<SERVICE_EOF
[Unit]
Description=Defect Hunter LLM Application
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
Group=root
WorkingDirectory=${APP_HOME}
Environment="PATH=${APP_HOME}/venv/bin:/usr/local/bin:/usr/bin:/bin"
Environment="DEFECT_HUNTER_HOME=${APP_HOME}"
EnvironmentFile=-${ENV_FILE}
ExecStart=${APP_HOME}/venv/bin/python main.py serve --host 0.0.0.0 --port ${APP_PORT}
Restart=on-failure
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
SERVICE_EOF

# ---------- 5. 环境文件：LLM Key 等敏感配置 ----------
# 关键设计：脚本不写入 Key，只在缺失时生成空模板；用户独立维护 ENV_FILE，
#          后续重新跑 deploy.sh 不会覆盖已填的 Key。
if [ ! -f "$ENV_FILE" ]; then
    log "生成环境文件模板 $ENV_FILE（请填入 Key 后重启）"
    cat > "$ENV_FILE" <<'ENV_EOF'
# LLM API Key（三选一即可；填好后 systemctl restart llm-app）
# ARK_API_KEY=ak-xxxxxxxx
# OPENAI_API_KEY=sk-xxxxxxxx
# ANTHROPIC_API_KEY=sk-ant-xxxxxxxx
ENV_EOF
    chmod 600 "$ENV_FILE"
    NEED_KEY_HINT=1
else
    log "保留现有环境文件 $ENV_FILE（不覆盖）"
    chmod 600 "$ENV_FILE" 2>/dev/null || true
fi

# 清理旧版残留：早期版本写到 override.conf，迁移到 ENV_FILE 后不再使用
LEGACY_OVERRIDE="/etc/systemd/system/${SERVICE_NAME}.service.d/override.conf"
if [ -f "$LEGACY_OVERRIDE" ]; then
    warn "检测到旧版 $LEGACY_OVERRIDE，已迁移到 $ENV_FILE 模式，建议删除：sudo rm $LEGACY_OVERRIDE"
fi

systemctl daemon-reload
systemctl enable "$SERVICE_NAME" >/dev/null 2>&1 || true
systemctl restart "$SERVICE_NAME"

# ---------- 6. Nginx 反向代理 ----------
log "配置 Nginx 反代到 127.0.0.1:${APP_PORT}"
NGINX_CONF_BODY=$(cat <<NGINX_EOF
server {
    listen 80;
    server_name _;
    client_max_body_size 50M;

    location / {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 300;
    }

    location /static/ {
        alias ${APP_HOME}/static/;
        expires 30d;
    }
}
NGINX_EOF
)

if [ -d /etc/nginx/conf.d ]; then
    echo "$NGINX_CONF_BODY" > /etc/nginx/conf.d/llm-app.conf
    rm -f /etc/nginx/conf.d/default.conf
else
    mkdir -p /etc/nginx/sites-available /etc/nginx/sites-enabled
    echo "$NGINX_CONF_BODY" > /etc/nginx/sites-available/llm-app
    ln -sf /etc/nginx/sites-available/llm-app /etc/nginx/sites-enabled/llm-app
    rm -f /etc/nginx/sites-enabled/default
    grep -q "sites-enabled" /etc/nginx/nginx.conf || \
        sed -i '/http {/a \    include /etc/nginx/sites-enabled/*;' /etc/nginx/nginx.conf
fi

nginx -t || fail "Nginx 配置校验失败"
systemctl restart nginx

# ---------- 7. 防火墙 ----------
log "放行 80/443"
set +e
if command -v ufw &>/dev/null && ufw status &>/dev/null; then
    ufw allow 80/tcp; ufw allow 443/tcp; ufw reload
elif command -v firewall-cmd &>/dev/null && systemctl is-active --quiet firewalld; then
    firewall-cmd --permanent --add-port=80/tcp --add-port=443/tcp
    firewall-cmd --reload
elif command -v iptables &>/dev/null; then
    iptables -C INPUT -p tcp --dport 80  -j ACCEPT 2>/dev/null || iptables -I INPUT -p tcp --dport 80  -j ACCEPT
    iptables -C INPUT -p tcp --dport 443 -j ACCEPT 2>/dev/null || iptables -I INPUT -p tcp --dport 443 -j ACCEPT
fi
set -e

# ---------- 8. 健康探测 ----------
log "等待应用就绪"
for i in $(seq 1 30); do
    if curl -fsS "http://127.0.0.1:${APP_PORT}/health" >/dev/null 2>&1 \
        || curl -fsS "http://127.0.0.1:${APP_PORT}/" >/dev/null 2>&1; then
        OK=1; break
    fi
    sleep 1
done

echo
if [ "${OK:-0}" = "1" ] && systemctl is-active --quiet "$SERVICE_NAME"; then
    log "==================== 部署成功 ===================="
    echo "  访问：http://<服务器公网IP>"
    echo "  本机：curl http://127.0.0.1:${APP_PORT}/"
    echo "  日志：journalctl -u $SERVICE_NAME -f"
    echo "  重启：systemctl restart $SERVICE_NAME"
    echo "  改 Key：编辑 $ENV_FILE 后 systemctl restart $SERVICE_NAME"
    if [ "${NEED_KEY_HINT:-0}" = "1" ]; then
        echo
        warn "首次部署：$ENV_FILE 是空模板，请填入 *_API_KEY 后重启服务："
        echo "    sudo vim $ENV_FILE"
        echo "    sudo systemctl restart $SERVICE_NAME"
    fi
else
    if [ "${NEED_KEY_HINT:-0}" = "1" ]; then
        warn "应用未就绪——大概率是 $ENV_FILE 还没填 LLM Key，请填入后 systemctl restart $SERVICE_NAME"
    fi
    fail "应用未就绪，查看日志：journalctl -u $SERVICE_NAME -n 50 --no-pager"
fi
