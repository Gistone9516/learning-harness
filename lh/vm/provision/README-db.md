# DB 과목 실습 VM 준비 안내

DB 과목은 리눅스 과목 VM과 따로 둔 VM을 쓴다(VM-20, VM-1). 기본 준비는 `README.md`의 네 단계와 같고, 아래는 DB 과목에서 더하는 부분이다. 명세는 `specs/v6/vm.md` 8a절이다. 키트는 VM을 대신 만들지 않는다.

## 1. VM 복제

- `lh-lab`을 복제해 새 VM으로 둔다. 과목 config의 `vm.vmx`와 `vm.host`는 리눅스 과목과 달라야 한다(VM-1).
- 준비하는 동안에만 NAT로 둔다.

## 2. 패키지 설치

```
sudo apt update
sudo apt install -y mysql-server python3
```

파이썬 스크립트는 `mysql` 명령줄로 DB를 읽으므로 따로 설치할 것이 없다. `pymysql`을 쓰려면 `sudo apt install -y python3-pymysql`을 더한다.

## 3. 예제 DB와 학습자 DB 계정

`db/lab-db.sql`을 VM으로 복사해 root로 실행한다. `lab` 데이터베이스에 students, courses, enrollments 표와 예제 행이 들어간다.

```
sudo mysql < lab-db.sql
```

learner 전용 DB 계정은 `lab`에만 권한을 준다. 비밀번호는 직접 정하고, 이 문서나 config에 적지 않는다.

```
sudo mysql -e "CREATE USER 'learner'@'localhost' IDENTIFIED BY '<비밀번호>';
GRANT ALL PRIVILEGES ON lab.* TO 'learner'@'localhost'; FLUSH PRIVILEGES;"
```

## 4. 접속 설정 파일과 sql 감싸개

`learner` 계정에서 접속 정보를 클라이언트 설정 파일에 둔다. 권한은 본인만 읽게 한다.

```
printf '[client]\nuser=learner\npassword=<비밀번호>\n' > ~/.lh-sql.cnf
chmod 600 ~/.lh-sql.cnf
```

키트는 기준 자료(MySQL `HELP`)를 `probe` 계정으로 묻는다. `probe` 계정의 홈에도 같은 파일을 만든다. 없으면 sql 단위의 기준 자료가 조용히 빠진다.

이 폴더의 `sql`을 VM에 설치한다.

```
sudo install -m 755 sql /usr/local/bin/sql
sql "SELECT COUNT(*) FROM students"
```

표 형식 결과가 나오면 된다. 이 명령은 셸 명령이라 셸 통합(`README.md` 3단계)이 실행 기록으로 잡는다. `mysql` 대화형 클라이언트 안에서 친 문장은 기록되지 않는다(VM-17).

## 5. 실습 스크립트 폴더

`db/scripts/`의 두 스크립트를 `learner`의 `~/lab-scripts/`에 둔다.

```
mkdir -p ~/lab-scripts
cp enroll_count.py student_report.py ~/lab-scripts/
python3 ~/lab-scripts/enroll_count.py
```

## 6. 셸 통합과 계정

`README.md`의 2단계(`learner`, `probe` 계정과 SSH 키)와 3단계(`lh-shell.sh`)를 같은 방법으로 한다.

## 7. 호스트 전용 네트워크와 clean 스냅숏

`README.md` 4단계와 같다. 호스트 전용으로 바꾸고, SSH 접속과 `sql "SELECT 1"`을 확인한 뒤 `clean` 스냅숏을 뜬다. 되돌리면 DB 데이터도 처음 상태로 돌아간다.
