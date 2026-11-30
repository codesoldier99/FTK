-- Minimal schema for SIL (same tables as factory xxp DB)
CREATE DATABASE IF NOT EXISTS xxp DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE xxp;

CREATE TABLE IF NOT EXISTS `tray` (
  `Tray_id` int NOT NULL AUTO_INCREMENT,
  `Detect_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  `Detect_duration` double DEFAULT NULL,
  PRIMARY KEY (`Tray_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `sample` (
  `Sample_id` int NOT NULL AUTO_INCREMENT,
  `Tray_id` int NOT NULL,
  `quality` varchar(255) DEFAULT NULL,
  `pic_path` varchar(512) DEFAULT NULL,
  `defection_num` int DEFAULT NULL,
  `pos` int DEFAULT NULL,
  PRIMARY KEY (`Sample_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `defection` (
  `Defection_id` int NOT NULL AUTO_INCREMENT,
  `Sample_id` int NOT NULL,
  `defection_type` varchar(255) DEFAULT NULL,
  `defection_pos` json DEFAULT NULL,
  `defection_size` double DEFAULT NULL,
  PRIMARY KEY (`Defection_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
