#!/usr/bin/env bash
# 실습 VM 안에서 root로 한 번 실행한다. README 2, 3단계를 한 번에 한다.
# 사용법: sudo bash setup-vm.sh "<이 PC의 SSH 공개 키 한 줄>"
# 같은 폴더에 lh-shell.sh가 있어야 한다. 여러 번 실행해도 결과는 같다.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "root로 실행해야 함: sudo bash $0 \"<공개 키>\"" >&2
  exit 1
fi
PUBKEY="${1:-}"
# Windows에서 만든 공개 키 파일은 줄 끝에 CR이 붙어 있다. 그대로 두면 키 줄이 sshd와 맞지 않는다.
PUBKEY="${PUBKEY//$'\r'/}"
if [[ -z "$PUBKEY" ]]; then
  echo "공개 키를 인자로 넣어야 함" >&2
  exit 1
fi
HERE="$(cd "$(dirname "$0")" && pwd)"
if [[ ! -f "$HERE/lh-shell.sh" ]]; then
  echo "lh-shell.sh가 같은 폴더에 없음" >&2
  exit 1
fi

# 학습에 쓰는 네트워크 도구와 man 페이지. 최소 설치본에는 빠져 있을 수 있다.
# 이미 깔려 있으면 건너뛴다. 호스트 전용으로 바꾼 뒤 다시 실행하면 인터넷이 없어 apt가 실패하기 때문이다.
PKGS=(iproute2 iputils-ping traceroute dnsutils net-tools man-db manpages)
if ! dpkg -s "${PKGS[@]}" >/dev/null 2>&1; then
  apt-get update -qq
  apt-get install -y -qq "${PKGS[@]}" >/dev/null
fi
# 최소 설치본은 man 페이지를 지워 두므로 다시 살린다. 없으면 기준 자료가 비어 판정이 보류된다.
if command -v unminimize >/dev/null 2>&1 && [[ -f /etc/dpkg/dpkg.cfg.d/excludes ]]; then
  yes | unminimize >/dev/null 2>&1 || true
fi

for u in learner probe; do
  id "$u" >/dev/null 2>&1 || useradd -m -s /bin/bash "$u"
  # 기본 셸 설정이 비어 있으면(정상 종료 없이 꺼져 내용이 날아간 경우) 시스템 기본본으로 되살린다.
  for f in .bashrc .profile .bash_logout; do
    if [[ ! -s "/home/$u/$f" && -s "/etc/skel/$f" ]]; then
      install -m 644 -o "$u" -g "$u" "/etc/skel/$f" "/home/$u/$f"
    fi
  done
  install -d -m 700 -o "$u" -g "$u" "/home/$u/.ssh"
  touch "/home/$u/.ssh/authorized_keys"
  grep -qxF "$PUBKEY" "/home/$u/.ssh/authorized_keys" || echo "$PUBKEY" >> "/home/$u/.ssh/authorized_keys"
  chown "$u:$u" "/home/$u/.ssh/authorized_keys"
  chmod 600 "/home/$u/.ssh/authorized_keys"
done

# probe는 표준 입력으로 받은 스크립트를 root로 실행하는 것만 비밀번호 없이 허용한다.
echo 'probe ALL=(root) NOPASSWD: /usr/bin/bash -s' > /etc/sudoers.d/lh-probe
chmod 440 /etc/sudoers.d/lh-probe
visudo -cf /etc/sudoers.d/lh-probe >/dev/null

# learner는 네트워크 설정을 바꾸는 실습(ip link set 등)에 root가 필요하다.
# 이 VM은 실습 전용이고 스냅숏으로 언제든 되돌리므로 비밀번호 없이 허용한다.
echo 'learner ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/lh-learner
chmod 440 /etc/sudoers.d/lh-learner
visudo -cf /etc/sudoers.d/lh-learner >/dev/null

# 학습자 셸에 셸 통합을 건다.
install -m 644 -o learner -g learner "$HERE/lh-shell.sh" /home/learner/.lh-shell.sh
LINE='[ -f ~/.lh-shell.sh ] && . ~/.lh-shell.sh'
grep -qxF "$LINE" /home/learner/.bashrc || echo "$LINE" >> /home/learner/.bashrc

# 접속할 때마다 나오는 업데이트, ESM 안내문을 끈다. 학습과 무관한 글이 터미널 절반을 차지한다.
install -m 644 -o learner -g learner /dev/null /home/learner/.hushlogin

systemctl enable --now ssh >/dev/null 2>&1 || true
# 방금 쓴 내용을 디스크에 내린다. 이 직후 VM을 전원 끄기로 꺼도 파일이 비지 않게 한다.
sync
echo "준비 끝. 이 PC에서 ssh -i <개인 키> learner@<VM 주소> 로 접속되는지 확인할 것"
