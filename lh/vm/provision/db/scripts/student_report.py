"""학생 한 명의 수강 성적을 출력한다. 사용: python3 student_report.py 이름"""
import os
import subprocess
import sys

CNF = os.environ.get("LH_SQL_CNF", os.path.expanduser("~/.lh-sql.cnf"))


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("사용법: student_report.py 이름", file=sys.stderr)
        return 2
    name = argv[1].replace("'", "''")
    query = (
        "SELECT c.title, IFNULL(e.score, '미입력') FROM enrollments e "
        "JOIN students s ON s.id = e.student_id JOIN courses c ON c.id = e.course_id "
        f"WHERE s.name = '{name}' ORDER BY c.id"
    )
    r = subprocess.run(
        ["mysql", f"--defaults-extra-file={CNF}", "-B", "-N", "lab", "-e", query],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        print(r.stderr.strip(), file=sys.stderr)
        return r.returncode
    if not r.stdout.strip():
        print("수강 기록이 없음")
        return 1
    for line in r.stdout.splitlines():
        title, score = line.split("\t")
        print(f"{title}: {score}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
