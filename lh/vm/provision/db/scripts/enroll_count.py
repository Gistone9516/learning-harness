"""과목별 수강 인원을 mysql 명령줄로 읽어 출력한다. 표준 라이브러리만 쓴다."""
import os
import subprocess
import sys

CNF = os.environ.get("LH_SQL_CNF", os.path.expanduser("~/.lh-sql.cnf"))
QUERY = (
    "SELECT c.title, COUNT(e.id) FROM courses c "
    "LEFT JOIN enrollments e ON e.course_id = c.id GROUP BY c.id ORDER BY c.id"
)


def main() -> int:
    r = subprocess.run(
        ["mysql", f"--defaults-extra-file={CNF}", "-B", "-N", "lab", "-e", QUERY],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        print(r.stderr.strip(), file=sys.stderr)
        return r.returncode
    for line in r.stdout.splitlines():
        title, n = line.split("\t")
        print(f"{title}: {n}명")
    return 0


if __name__ == "__main__":
    sys.exit(main())
