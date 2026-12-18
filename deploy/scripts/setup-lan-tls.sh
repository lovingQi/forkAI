#!/usr/bin/env bash
# 纯离线内网 HTTPS 证书签发脚本（兼容 OpenSSL 1.1.1f 与 OpenSSL 3.x）
#
# 用法：
#   ./deploy/scripts/setup-lan-tls.sh                         # 自动探测本机局域网 IP
#   ./deploy/scripts/setup-lan-tls.sh --ip 172.10.25.151      # 指定一个或多个 IP
#   ./deploy/scripts/setup-lan-tls.sh --ca-dir /path/to/ca --ip 172.10.25.151
#
# 说明：
# - 首次运行会在 CA 目录生成 10 年期内部根 CA（ca.key / ca.crt）；再次运行默认复用已有 CA，
#   不会让已信任该根证书的手机/平板失效（如需重建根 CA 请显式加 --force-ca）。
# - 服务端证书默认 825 天（满足 iOS/iPadOS 自定义 CA 最长 825 天限制），含 IP SAN。
# - 输出目录默认为 services/core/config/tls（已 gitignore，私钥权限 600）。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

OUT_DIR="$REPO_ROOT/services/core/config/tls"
CA_DIR=""
DAYS=825
CA_DAYS=3650
CA_CN="EasyFork LAN Root CA"
ORG="EasyFork"
FORCE_CA=0
IPS=()
DNSS=()

usage() {
  cat <<'EOF'
用法: setup-lan-tls.sh [选项]
  --ip <IPv4>        服务端证书包含的局域网 IP（可重复传多个；不传则自动探测本机 IPv4）
  --dns <HOST>       服务端证书额外包含的 DNS 域名（可重复传多个）
  --out-dir <DIR>    服务端证书输出目录（默认: services/core/config/tls）
  --ca-dir <DIR>     根 CA 存放/复用目录（默认与 --out-dir 相同；多车共用根 CA 时可单独指定）
  --days <N>         服务端证书有效期天数（默认: 825，兼容 iOS/Android）
  --ca-cn <NAME>     根 CA 显示名称（默认: EasyFork LAN Root CA）
  --force-ca         强制重新生成根 CA（会覆盖旧 CA，已安装旧 CA 的手机需重装）
  -h, --help         显示帮助
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ip)
      [[ $# -ge 2 ]] || { echo "缺少 --ip 参数" >&2; exit 2; }
      IPS+=("$2"); shift 2 ;;
    --dns)
      [[ $# -ge 2 ]] || { echo "缺少 --dns 参数" >&2; exit 2; }
      DNSS+=("$2"); shift 2 ;;
    --out-dir)
      [[ $# -ge 2 ]] || { echo "缺少 --out-dir 参数" >&2; exit 2; }
      OUT_DIR="$2"; shift 2 ;;
    --ca-dir)
      [[ $# -ge 2 ]] || { echo "缺少 --ca-dir 参数" >&2; exit 2; }
      CA_DIR="$2"; shift 2 ;;
    --days)
      [[ $# -ge 2 ]] || { echo "缺少 --days 参数" >&2; exit 2; }
      DAYS="$2"; shift 2 ;;
    --ca-cn)
      [[ $# -ge 2 ]] || { echo "缺少 --ca-cn 参数" >&2; exit 2; }
      CA_CN="$2"; shift 2 ;;
    --force-ca)
      FORCE_CA=1; shift ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

command -v openssl >/dev/null 2>&1 || { echo "未找到 openssl，请先安装 openssl" >&2; exit 1; }

if [[ -z "$CA_DIR" ]]; then
  CA_DIR="$OUT_DIR"
fi

if [[ ${#IPS[@]} -eq 0 ]]; then
  while IFS= read -r ip; do
    [[ -n "$ip" ]] && IPS+=("$ip")
  done < <(ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | sort -u)
fi

if [[ ${#IPS[@]} -eq 0 ]]; then
  echo "警告：未探测到全局 IPv4，将仅签发 127.0.0.1（建议显式传 --ip <车端局域网IP>）" >&2
fi

mkdir -p "$OUT_DIR" "$CA_DIR"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

CA_KEY="$CA_DIR/ca.key"
CA_CRT="$CA_DIR/ca.crt"
SRV_KEY="$OUT_DIR/server.key"
SRV_CRT="$OUT_DIR/server.crt"

# 1. 生成或复用根 CA
if [[ $FORCE_CA -eq 1 || ! -f "$CA_KEY" || ! -f "$CA_CRT" ]]; then
  echo "[tls] 生成内部根 CA ($CA_CN, ${CA_DAYS} 天)..."
  cat > "$TMP_DIR/ca.cnf" <<EOF
[req]
distinguished_name = dn
x509_extensions = v3_ca
prompt = no

[dn]
O = $ORG
CN = $CA_CN

[v3_ca]
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always,issuer
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
EOF
  openssl genrsa -out "$CA_KEY" 2048 2>/dev/null
  chmod 600 "$CA_KEY"
  openssl req -x509 -new -nodes -key "$CA_KEY" -sha256 -days "$CA_DAYS" \
    -out "$CA_CRT" -config "$TMP_DIR/ca.cnf"
  chmod 644 "$CA_CRT"
else
  echo "[tls] 复用已有根 CA: $CA_CRT"
fi

# 若 CA 目录与输出目录不同，只复制公开证书 ca.crt 到输出目录供手机扫码下载（不复制 ca.key）
if [[ "$(cd "$CA_DIR" && pwd)" != "$(cd "$OUT_DIR" && pwd)" ]]; then
  cp "$CA_CRT" "$OUT_DIR/ca.crt"
  chmod 644 "$OUT_DIR/ca.crt"
fi

# 2. 构造 SAN（始终包含 127.0.0.1 与 localhost，去重所有 --ip / --dns）
PRIMARY_CN="${IPS[0]:-localhost}"
SAN_LINES=()
add_ip_san() {
  local ip="$1"
  for existing in "${SAN_LINES[@]:-}"; do
    [[ "$existing" == "IP:$ip" ]] && return 0
  done
  SAN_LINES+=("IP:$ip")
}
add_dns_san() {
  local host="$1"
  for existing in "${SAN_LINES[@]:-}"; do
    [[ "$existing" == "DNS:$host" ]] && return 0
  done
  SAN_LINES+=("DNS:$host")
}

for ip in "${IPS[@]:-}"; do
  [[ -n "$ip" ]] && add_ip_san "$ip"
done
add_ip_san "127.0.0.1"
add_dns_san "localhost"
for host in "${DNSS[@]:-}"; do
  [[ -n "$host" ]] && add_dns_san "$host"
done

cat > "$TMP_DIR/server.cnf" <<EOF
[req]
distinguished_name = dn
req_extensions = req_ext
prompt = no

[dn]
O = $ORG
CN = $PRIMARY_CN

[req_ext]
subjectAltName = @alt_names

[v3_server]
authorityKeyIdentifier = keyid,issuer
subjectKeyIdentifier = hash
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = @alt_names

[alt_names]
EOF

ip_idx=1
dns_idx=1
for entry in "${SAN_LINES[@]}"; do
  if [[ "$entry" == IP:* ]]; then
    echo "IP.${ip_idx} = ${entry#IP:}" >> "$TMP_DIR/server.cnf"
    ip_idx=$((ip_idx + 1))
  else
    echo "DNS.${dns_idx} = ${entry#DNS:}" >> "$TMP_DIR/server.cnf"
    dns_idx=$((dns_idx + 1))
  fi
done

echo "[tls] 签发车端服务端证书 (CN=$PRIMARY_CN, ${DAYS} 天)..."
openssl genrsa -out "$SRV_KEY" 2048 2>/dev/null
chmod 600 "$SRV_KEY"
openssl req -new -key "$SRV_KEY" -out "$TMP_DIR/server.csr" -config "$TMP_DIR/server.cnf"
openssl x509 -req -in "$TMP_DIR/server.csr" -CA "$CA_CRT" -CAkey "$CA_KEY" -CAcreateserial \
  -CAserial "$TMP_DIR/ca.srl" -out "$SRV_CRT" -days "$DAYS" -sha256 \
  -extfile "$TMP_DIR/server.cnf" -extensions v3_server 2>/dev/null
chmod 644 "$SRV_CRT"

echo "[tls] 校验证书链:"
openssl verify -CAfile "$CA_CRT" "$SRV_CRT"
echo "[tls] 服务端证书 SAN:"
openssl x509 -in "$SRV_CRT" -noout -text | grep -A1 "Subject Alternative Name" || true
echo ""
echo "[tls] 完成！文件位置："
echo "  根证书 (可发给手机/平板安装): $OUT_DIR/ca.crt"
echo "  服务端证书: $SRV_CRT"
echo "  服务端私钥: $SRV_KEY"
echo ""
echo "重启 forkai-core 后将自动启用 HTTPS（默认端口 19443），车载屏本机 http://127.0.0.1:19000 不受影响。"
