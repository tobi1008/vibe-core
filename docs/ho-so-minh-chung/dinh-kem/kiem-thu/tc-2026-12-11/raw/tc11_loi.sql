-- TC11: tệp .sql lỗi có chủ đích (câu lệnh 2 sai cú pháp, câu lệnh 4 tham chiếu bảng không tồn tại)
DROP TABLE IF EXISTS `notes`;
CREATE TABLE `notes` (`id` int NOT NULL AUTO_INCREMENT, `content` varchar(255) NOT NULL, `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (`id`));
INSERT INTO `notes` (`content`) VALUES ('TC11 loi: dong truoc cau loi');
INSERT INTO notes (content VALUES ('thieu dau dong ngoac');
INSERT INTO `notes` (`content`) VALUES ('TC11 loi: dong sau cau loi');
INSERT INTO bang_khong_ton_tai (x) VALUES (1);
