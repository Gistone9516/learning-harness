-- 실습용 작은 예제 DB (VM-20). root로 한 번 실행해 lab 데이터베이스를 만든다.
DROP DATABASE IF EXISTS lab;
CREATE DATABASE lab CHARACTER SET utf8mb4;
USE lab;

CREATE TABLE students (
    id INT PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(30) NOT NULL,
    grade TINYINT NOT NULL,
    email VARCHAR(60)
);

CREATE TABLE courses (
    id INT PRIMARY KEY AUTO_INCREMENT,
    title VARCHAR(40) NOT NULL,
    credits TINYINT NOT NULL
);

CREATE TABLE enrollments (
    id INT PRIMARY KEY AUTO_INCREMENT,
    student_id INT NOT NULL,
    course_id INT NOT NULL,
    score INT,
    FOREIGN KEY (student_id) REFERENCES students(id),
    FOREIGN KEY (course_id) REFERENCES courses(id)
);

INSERT INTO students (name, grade, email) VALUES
    ('김하늘', 1, 'haneul@example.com'),
    ('이도윤', 2, 'doyun@example.com'),
    ('박서연', 2, 'seoyeon@example.com'),
    ('최민준', 3, NULL),
    ('정유나', 1, 'yuna@example.com'),
    ('한지호', 3, 'jiho@example.com');

INSERT INTO courses (title, credits) VALUES
    ('데이터베이스', 3),
    ('운영체제', 3),
    ('네트워크', 2),
    ('알고리즘', 3),
    ('파이썬 기초', 2);

INSERT INTO enrollments (student_id, course_id, score) VALUES
    (1, 1, 88), (1, 5, 92), (2, 1, 75), (2, 2, 81),
    (3, 2, 67), (3, 3, NULL), (4, 4, 95), (5, 5, 79),
    (6, 1, 83), (6, 4, 71);
