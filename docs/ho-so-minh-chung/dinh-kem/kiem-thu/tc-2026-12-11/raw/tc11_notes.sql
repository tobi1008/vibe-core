-- TC11: dữ liệu mẫu cho vibe-sample-be (định dạng giống mysqldump)
DROP TABLE IF EXISTS `notes`;
CREATE TABLE `notes` (
  `id` int NOT NULL AUTO_INCREMENT,
  `content` varchar(255) NOT NULL,
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
INSERT INTO `notes` (`id`, `content`) VALUES (1,'TC11 ghi chu mau 1'),(2,'TC11 ghi chu mau 2'),(3,'TC11 ghi chu mau 3');
DROP TABLE IF EXISTS `tc11_products`;
CREATE TABLE `tc11_products` (
  `sku` varchar(20) NOT NULL,
  `name` varchar(100) NOT NULL,
  `price` int NOT NULL,
  PRIMARY KEY (`sku`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
INSERT INTO `tc11_products` VALUES ('SP01','But bi',5000),('SP02','Vo 96 trang',12000);
