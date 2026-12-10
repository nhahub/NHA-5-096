#!/usr/bin/env bash
# Lets the Docker stack's containers (subnet NEXUS_SUBNET, default 172.31.250.0/24) reach WAHA on the host
# (port 3005). The server's default firewall rejects all inbound traffic except 22/80/443, including traffic
# from Docker networks. Idempotent: applies the rule live and saves it in /etc/iptables/rules.v4 (reboot-safe).
#   deploy/allow-waha-from-docker.sh [subnet]
set -Eeuo pipefail
subnet="${1:-${NEXUS_SUBNET:-172.31.250.0/24}}"
rule=(-s "$subnet" -p tcp -m state --state NEW -m tcp --dport 3005 -m comment --comment "nexus docker -> waha" -j ACCEPT)
rules_file=/etc/iptables/rules.v4

if ! sudo iptables -C INPUT "${rule[@]}" 2>/dev/null; then
  # Insert right before the catch-all REJECT (or append if there is none).
  pos="$(sudo iptables -L INPUT --line-numbers -n | awk '$2=="REJECT" && $5=="0.0.0.0/0" {print $1; exit}')"
  if [[ -n "$pos" ]]; then sudo iptables -I INPUT "$pos" "${rule[@]}"; else sudo iptables -A INPUT "${rule[@]}"; fi
  echo "firewall: allowed $subnet -> :3005 (live)"
fi

if [[ -f "$rules_file" ]] && ! sudo grep -q -- "-s $subnet .*--dport 3005" "$rules_file"; then
  line="-A INPUT -s $subnet -p tcp -m state --state NEW -m tcp --dport 3005 -m comment --comment \"nexus docker -> waha\" -j ACCEPT"
  sudo cp -a "$rules_file" "${rules_file}.before-nexus"
  # Put it before the INPUT catch-all REJECT line.
  sudo awk -v add="$line" '!done && /^-A INPUT -j REJECT/ {print add; done=1} {print}' "${rules_file}.before-nexus" |
    sudo tee "$rules_file" >/dev/null
  echo "firewall: saved the rule in $rules_file (backup: ${rules_file}.before-nexus)"
fi
