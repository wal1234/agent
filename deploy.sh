#!/bin/bash
set -e

# 自动部署脚本 for LLM集成项目
# 支持 Ubuntu 20.04+/Debian 10+/CentOS 7+/OpenCloudOS 9+

echo "=== 开始自动部署 ==="

# 检查是否是root用户
if [ "$EUID" -ne 0 ]
  then echo "错误: 请使用root用户执行此脚本"
  exit 1
fi

# 检测系统版本
if [ -f /etc/os-release ]; then
    . /etc/os-release
    OS=$ID
    VERSION_ID=$VERSION_ID
else
    echo "错误: 无法识别操作系统"
    exit 1
fi

echo "检测到系统: $OS $VERSION_ID"

# 安装系统依赖
echo "=== 安装系统依赖 ==="
if [ "$OS" = "ubuntu" ] || [ "$OS" = "debian" ]; then
    apt update -y
    apt install -y git python3.9 python3-pip python3.9-venv nginx curl wget
elif [ "$OS" = "centos" ] || [ "$OS" = "rhel" ]; then
    yum install -y epel-release
    yum install -y git python3.9 python3.9-pip nginx curl wget
elif [ "$OS" = "opencloudos" ]; then
    # 适配OpenCloudOS 9+，启用CRB仓库
    dnf config-manager --set-enabled crb -y 2>/dev/null || true
    dnf install -y git python3 python3-pip nginx curl wget -y
else
    echo "错误: 不支持的操作系统 $OS"
    exit 1
fi

# 验证Python安装
echo "=== 验证Python安装 ==="
PYTHON_BIN=$(which python3.9 || which python3 || which python)
if [ -z "$PYTHON_BIN" ]; then
    echo "错误: Python安装失败"
    exit 1
fi
PYTHON_VERSION=$($PYTHON_BIN --version | cut -d' ' -f2)
echo "Python版本: $PYTHON_VERSION"

# 配置Python虚拟环境
echo "=== 配置Python虚拟环境 ==="
cd /mnt/d/AI/zhinengtest
if [ ! -d "venv" ]; then
    $PYTHON_BIN -m venv venv
fi
source venv/bin/activate
pip install --upgrade pip setuptools wheel

# 安装项目依赖
echo "=== 安装项目依赖 ==="
pip install -r requirements.txt

# 配置systemd服务
echo "=== 配置应用服务 ==="
cat > /etc/systemd/system/llm-app.service << 'SERVICE_EOF'
[Unit]
Description=LLM Integration Application
After=network.target nginx.service

[Service]
User=root
Group=root
WorkingDirectory=/mnt/d/AI/zhinengtest
Environment="PATH=/mnt/d/AI/zhinengtest/venv/bin"
ExecStart=/mnt/d/AI/zhinengtest/venv/bin/python main.py
Restart=always
RestartSec=5
StandardOutput=journal+console
StandardError=journal+console

[Install]
WantedBy=multi-user.target
SERVICE_EOF

systemctl daemon-reload
systemctl enable llm-app
systemctl start llm-app

# 配置Nginx反向代理
echo "=== 配置Nginx反向代理 ==="
cat > /etc/nginx/sites-available/llm-app << 'NGINX_EOF'
server {
    listen 80;
    server_name _;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300;
    }

    # 静态文件服务（如果有）
    location /static/ {
        alias /mnt/d/AI/zhinengtest/static/;
        expires 30d;
    }
}
NGINX_EOF

# 启用站点配置
if [ -d /etc/nginx/sites-enabled ]; then
    if [ -f /etc/nginx/sites-enabled/default ]; then
        rm /etc/nginx/sites-enabled/default
    fi
    ln -sf /etc/nginx/sites-available/llm-app /etc/nginx/sites-enabled/
else
    # 适配CentOS/OpenCloudOS的Nginx配置路径
    mkdir -p /etc/nginx/sites-available /etc/nginx/sites-enabled
    echo "include /etc/nginx/sites-enabled/*.conf;" >> /etc/nginx/nginx.conf
    ln -sf /etc/nginx/sites-available/llm-app /etc/nginx/sites-enabled/
fi

# 验证Nginx配置
nginx -t
if [ $? -eq 0 ]; then
    systemctl restart nginx
    echo "Nginx配置成功，已重启"
else
    echo "错误: Nginx配置无效，请检查"
    exit 1
fi

# 开放防火墙端口
echo "=== 配置防火墙 ==="
if command -v ufw &> /dev/null; then
    ufw allow 80/tcp
    ufw allow 443/tcp
    ufw reload
elif command -v firewall-cmd &> /dev/null; then
    firewall-cmd --permanent --add-service=http
    firewall-cmd --permanent --add-service=https
    firewall-cmd --reload
fi

# 检查服务状态
echo "=== 检查服务状态 ==="
sleep 3
if systemctl is-active --quiet llm-app; then
    echo "✅ 应用服务运行正常"
else
    echo "❌ 应用服务启动失败，请执行 journalctl -u llm-app -f 查看日志"
    exit 1
fi

if systemctl is-active --quiet nginx; then
    echo "✅ Nginx服务运行正常"
else
    echo "❌ Nginx服务启动失败，请执行 journalctl -u nginx -f 查看日志"
    exit 1
fi

echo ""
echo "=== 部署完成 ==="
echo "应用已成功部署，可通过服务器IP访问（端口80）"
echo "常用命令："
echo "  查看应用日志：journalctl -u llm-app -f"
echo "  重启应用：systemctl restart llm-app"
echo "  停止应用：systemctl stop llm-app"
echo "  查看Nginx日志：tail -f /var/log/nginx/access.log /var/log/nginx/error.log"
