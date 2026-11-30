#!/bin/bash
# Boot script for the Hisaab demo server (Amazon Linux 2023, arm64).
# Runs the web app behind Caddy (automatic HTTPS on a sslip.io name). Secrets come from SSM at
# boot and live only in a root-readable file; nothing secret is in this script.
set -euo pipefail

REGION=ap-south-1
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGISTRY=${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com
IMAGE=${REGISTRY}/hisaab-demo:api
HOST=__HOST__

dnf install -y docker
systemctl enable --now docker

mkdir -p /opt/hisaab/data /opt/hisaab/caddy
chown 1000:1000 /opt/hisaab/data
aws ssm get-parameter --region "$REGION" --name /hisaab-demo/api-env --with-decryption \
  --query Parameter.Value --output text > /opt/hisaab/api.env
chmod 600 /opt/hisaab/api.env

cat > /opt/hisaab/caddy/Caddyfile <<EOF
${HOST} {
  encode gzip
  reverse_proxy api:8000
}
EOF

cat > /usr/local/bin/hisaab-up <<EOF
#!/bin/bash
# (Re)start the web app with the latest image: run after pushing a new image.
set -euo pipefail
aws ecr get-login-password --region ${REGION} | docker login --username AWS --password-stdin ${REGISTRY}
docker pull ${IMAGE}
docker network inspect hisaab >/dev/null 2>&1 || docker network create hisaab
docker rm -f api >/dev/null 2>&1 || true
docker run -d --name api --restart unless-stopped --network hisaab \\
  --env-file /opt/hisaab/api.env -v /opt/hisaab/data:/data ${IMAGE}
docker inspect caddy >/dev/null 2>&1 || docker run -d --name caddy --restart unless-stopped \\
  --network hisaab -p 80:80 -p 443:443 \\
  -v /opt/hisaab/caddy/Caddyfile:/etc/caddy/Caddyfile -v caddy_data:/data caddy:2
EOF
chmod 700 /usr/local/bin/hisaab-up
/usr/local/bin/hisaab-up

# The demo worker and contractor, once.
sleep 8
docker exec api uv run --no-sync python scripts/seed_demo.py --contractor Uttam || true

# Place due reminders every 15 minutes; check any unchecked entry every 30.
for job in remind:15 recheck:30; do
  name=${job%%:*}; every=${job##*:}
  cat > /etc/systemd/system/hisaab-${name}.service <<EOF
[Unit]
Description=Hisaab ${name}
[Service]
Type=oneshot
ExecStart=/usr/bin/docker exec api uv run --no-sync hisaab-${name}
EOF
  cat > /etc/systemd/system/hisaab-${name}.timer <<EOF
[Unit]
Description=Hisaab ${name} every ${every} minutes
[Timer]
OnCalendar=*:0/${every}
Persistent=true
[Install]
WantedBy=timers.target
EOF
done
systemctl daemon-reload
systemctl enable --now hisaab-remind.timer hisaab-recheck.timer
