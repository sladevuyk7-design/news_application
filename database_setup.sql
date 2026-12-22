-- Run once in MariaDB as an administrator (for example: mysql -u root -p).
-- Replace change-this-password with the DB_PASSWORD in your .env file.
CREATE DATABASE IF NOT EXISTS news_db
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'news_user'@'localhost'
    IDENTIFIED BY 'change-this-password';
CREATE USER IF NOT EXISTS 'news_user'@'127.0.0.1'
    IDENTIFIED BY 'change-this-password';

GRANT ALL PRIVILEGES ON news_db.* TO 'news_user'@'localhost';
GRANT ALL PRIVILEGES ON news_db.* TO 'news_user'@'127.0.0.1';
-- Django's test runner creates and drops a database called test_news_db.
GRANT ALL PRIVILEGES ON test_news_db.* TO 'news_user'@'localhost';
GRANT ALL PRIVILEGES ON test_news_db.* TO 'news_user'@'127.0.0.1';
FLUSH PRIVILEGES;
