# 云服务器一键部署指南

## 前置条件
1. 云服务器操作系统：Ubuntu 20.04+/Debian 10+/CentOS 7+/OpenCloudOS
2. 已使用root用户登录服务器
3. 服务器80端口已开放（安全组/防火墙放行）

## 部署步骤（无脑操作即可）
### 1. 克隆项目到服务器
```bash
git clone <你的项目仓库地址> /mnt/d/AI/zhinengtest
cd /mnt/d/AI/zhinengtest
```

### 2. 执行一键部署脚本
```bash
./deploy.sh
```

### 3. 部署完成
等待脚本执行完毕，所有服务会自动启动，直接访问服务器公网IP即可使用应用。

## 部署后常用操作
### 查看应用运行日志
```bash
journalctl -u llm-app -f
```

### 重启应用
```bash
systemctl restart llm-app
```

### 停止应用
```bash
systemctl stop llm-app
```

### 查看Nginx日志
```bash
# 访问日志
tail -f /var/log/nginx/access.log
# 错误日志
tail -f /var/log/nginx/error.log
```

### 重新部署最新代码
```bash
cd /mnt/d/AI/zhinengtest
git pull
systemctl restart llm-app
```

## 常见问题
1. **脚本执行报错Python找不到**：脚本会自动适配不同系统的Python版本，如遇特殊情况可手动修改脚本中Python路径
2. **访问IP打不开页面**：检查安全组是否放行80端口，检查Nginx状态`systemctl status nginx`
3. **应用启动失败**：查看应用日志`journalctl -u llm-app -f`，通常是配置文件缺失或依赖安装失败

## 快速创建配置文件（echo命令直接执行）
### 1. 快速创建环境变量配置文件 .env
```bash
echo "# 应用配置
APP_PORT=8000
APP_DEBUG=false
# LLM API配置
OPENAI_API_KEY=你的API密钥
OPENAI_BASE_URL=https://api.openai.com/v1
# 数据库配置（如果需要）
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root
DB_PASSWORD=你的数据库密码
DB_NAME=llm_app" > /mnt/d/AI/zhinengtest/.env
```

### 2. 快速创建自定义Nginx配置（如需修改端口/域名）
```bash
echo "server {
    listen 80;
    server_name 你的域名.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 300;
    }

    location /static/ {
        alias /mnt/d/AI/zhinengtest/static/;
        expires 30d;
    }
}" > /etc/nginx/sites-available/llm-app
# 生效配置
nginx -t && systemctl restart nginx
```

### 3. 快速创建自定义systemd服务配置（如需修改启动参数）
```bash
echo "[Unit]
Description=LLM Integration Application
After=network.target nginx.service

[Service]
User=root
Group=root
WorkingDirectory=/mnt/d/AI/zhinengtest
Environment=\"PATH=/mnt/d/AI/zhinengtest/venv/bin\"
Environment=\"APP_ENV=production\"
ExecStart=/mnt/d/AI/zhinengtest/venv/bin/python main.py --port 8000
Restart=always
RestartSec=5
StandardOutput=journal+console
StandardError=journal+console

[Install]
WantedBy=multi-user.target" > /etc/systemd/system/llm-app.service
# 生效配置
systemctl daemon-reload && systemctl restart llm-app
```

### 4. 快速创建requirements.txt（如果缺失）
```bash
echo "fastapi==0.104.1
uvicorn==0.24.0
openai==1.3.5
pydantic==2.5.0
python-dotenv==1.0.0
requests==2.31.0
pyyaml==6.0.1" > /mnt/d/AI/zhinengtest/requirements.txt
```
