-- 工厂 xxp 库的表结构，逐字取自工厂导出 doc/mysql.sql（MySQL 8.2.0，2024-09-11 导出），只去掉了 AUTO_INCREMENT 初值。
-- 注意：工厂 tray 表没有 Detect_duration 字段，datebase/DB.py 启动时用 ALTER TABLE 自动加上（孪生同样走这条路）。
CREATE DATABASE IF NOT EXISTS xxp DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE xxp;

CREATE TABLE IF NOT EXISTS `defection` (
  `Defection_id` int NOT NULL AUTO_INCREMENT,
  `Sample_id` int NOT NULL,
  `defection_type` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci DEFAULT NULL,
  `defection_pos` json DEFAULT NULL,
  `defection_size` double DEFAULT NULL,
  PRIMARY KEY (`Defection_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `sample` (
  `Sample_id` int NOT NULL AUTO_INCREMENT,
  `Tray_id` int NOT NULL,
  `quality` varchar(255) DEFAULT NULL,
  `pic_path` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci DEFAULT NULL,
  `defection_num` int DEFAULT NULL,
  `pos` int DEFAULT NULL,
  PRIMARY KEY (`Sample_id`) USING BTREE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `tray` (
  `Tray_id` int NOT NULL AUTO_INCREMENT,
  `Detect_time` datetime NOT NULL ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`Tray_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
