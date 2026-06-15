#!/bin/bash
set -e

# 自动部署脚本 for LLM集成项目
# 全系统适配：Ubuntu 20.04+/Debian 10+/CentOS 7+/OpenCloudOS 9+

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
    apt install -y git python3 python3-pip python3-venv nginx curl wget -y
elif [ "$OS" = "opencloudos" ]; then
    # OpenCloudOS 9+ 适配：使用dnf包管理器，适配默认Python版本
    dnf install -y git python3 python3-pip nginx curl wget -y
elif [ "$OS" = "centos" ] || [ "$OS" = "rhel" ]; then
    if command -v dnf &> /dev/null; then
        dnf install -y git python3 python3-pip nginx curl wget -y
    else
        yum install -y git python3 python3-pip nginx curl wget -y
    fi
else
    echo "错误: 不支持的操作系统 $OS"
    exit 1
fi

# 自动识别最高版本Python
echo "=== 识别Python版本 ==="
PYTHON_BIN=$(which python3.12 2>/dev/null || which python3.11 2>/dev/null || which python3.10 2>/dev/null || which python3.9 2>/dev/null || which python3 2>/dev/null || which python 2>/dev/null)
if [ -z "$PYTHON_BIN" ]; then
    echo "错误: Python安装失败"
    exit 1
fi
PYTHON_VERSION=$($PYTHON_BIN --version | cut -d' ' -f2)
echo "使用Python版本: $PYTHON_VERSION ($PYTHON_BIN)"

# 配置Python虚拟环境
echo "=== 配置Python虚拟环境 ==="
cd /mnt/d/AI/zhinengtest
if [ ! -d "venv" ]; then
    $PYTHON_BIN -m venv venv
fi
source venv/bin/activate
pip install --upgrade pip setuptools wheel -i https://pypi.tuna.tsinghua.edu.cn/simple

# 安装项目依赖
echo "=== 安装项目依赖 ==="
if [ -f "requirements.txt" ]; then
    pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
else
    echo "警告: 未找到requirements.txt，跳过依赖安装"
fi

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
ExecStart=/mnt/d/AI/zhinengtest/venv/bin/python main.py serve
Restart=always
RestartSec=5
StandardOutput=journal+console
StandardError=journal+console

[Install]
WantedBy=multi-user.target
SERVICE_EOF

systemctl daemon-reload
systemctl enable llm-app
systemctl restart llm-app

# 适配Nginx配置目录
echo "=== 配置Nginx反向代理 ==="
if [ -d /etc/nginx/conf.d ]; then
    # CentOS/OpenCloudOS 风格：使用conf.d目录
    cat > /etc/nginx/conf.d/llm-app.conf << 'NGINX_EOF'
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

    location /static/ {
        alias /mnt/d/AI/zhinengtest/static/;
        expires 30d;
    }
}
NGINX_EOF
    # 删除默认配置避免冲突
    rm -f /etc/nginx/conf.d/default.conf
else
    # Ubuntu/Debian 风格：使用sites-available目录
    mkdir -p /etc/nginx/sites-available /etc/nginx/sites-enabled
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

    location /static/ {
        alias /mnt/d/AI/zhinengtest/static/;
        expires 30d;
    }
}
NGINX_EOF
    if ! grep -q "sites-enabled" /etc/nginx/nginx.conf; then
        sed -i '/http {/a \    include /etc/nginx/sites-enabled/*.conf;' /etc/nginx/nginx.conf
    fi
    rm -f /etc/nginx/sites-enabled/default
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

# 兼容多种防火墙配置（防火墙配置失败不应阻断部署，故关闭 set -e 子段）
echo "=== 配置防火墙规则 ==="
set +e
if command -v ufw &> /dev/null && ufw status &> /dev/null; then
    ufw allow 80/tcp
    ufw allow 443/tcp
    ufw reload
    echo "已配置ufw防火墙放行80/443端口"
elif command -v firewall-cmd &> /dev/null && systemctl is-active --quiet firewalld; then
    firewall-cmd --permanent --add-service=http --add-service=https
    firewall-cmd --permanent --add-port=80/tcp --add-port=443/tcp
    firewall-cmd --reload
    echo "已配置firewalld防火墙放行80/443端口"
elif command -v iptables &> /dev/null; then
    iptables -C INPUT -p tcp --dport 80 -j ACCEPT 2>/dev/null || iptables -I INPUT -p tcp --dport 80 -j ACCEPT
    iptables -C INPUT -p tcp --dport 443 -j ACCEPT 2>/dev/null || iptables -I INPUT -p tcp --dport 443 -j ACCEPT
    # 持久化（不同发行版工具不同，能存就存，存不了就提示）
    if command -v netfilter-persistent &> /dev/null; then
        netfilter-persistent save && echo "iptables 规则已通过 netfilter-persistent 持久化"
    elif command -v service &> /dev/null && service iptables save &> /dev/null; then
        echo "iptables 规则已通过 service iptables save 持久化"
    else
        echo "提示：iptables 规则已生效但未持久化，重启后失效。请安装 iptables-persistent 或自行保存规则"
    fi
    echo "已配置iptables防火墙放行80/443端口"
else
    echo "未检测到可用防火墙，跳过防火墙配置"
fi
set -e
echo "提示：如果你使用腾讯云/阿里云等云服务器，请在云控制台安全组放行80/443端口"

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
echo "应用已成功部署，访问地址：http://你的服务器公网IP"
echo "常用命令："
echo "  查看应用日志：journalctl -u llm-app -f"
echo "  重启应用：systemctl restart llm-app"
echo "  停止应用：systemctl stop llm-app"
echo "  查看Nginx日志：tail -f /var/log/nginx/access.log /var/log/nginx/error.log"
