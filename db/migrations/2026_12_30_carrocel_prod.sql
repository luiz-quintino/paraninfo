-- Run once against the target Paraninfo MySQL database after a verified backup.

CREATE TABLE `dbparaninfo_dev`.`tbcarrocel` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `data` DATE NOT NULL,
  `titulo` VARCHAR(45) NOT NULL,
  `texto` TEXT NOT NULL,
  `likes` INT UNSIGNED NOT NULL DEFAULT 0,
  `inicio` DATETIME NOT NULL,
  `validade` DATETIME NOT NULL,
  `privado` TINYINT(1) NOT NULL DEFAULT 0,
  `comissao_id` INT NOT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_tbcarrocel_validade` (`comissao_id`, `inicio`, `validade`, `privado`),
  CONSTRAINT `fk_tbcarrocel_comissao`
    FOREIGN KEY (`comissao_id`)
    REFERENCES `dbparaninfo_dev`.`tbcomissao` (`id`)
    ON DELETE RESTRICT
    ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `dbparaninfo_dev`.`tbimg` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `carrocel_id` INT NOT NULL,
  `arquivo` VARCHAR(100) NOT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_tbimg_carrocel` (`carrocel_id`),
  CONSTRAINT `fk_tbimg_carrocel`
    FOREIGN KEY (`carrocel_id`)
    REFERENCES `dbparaninfo_dev`.`tbcarrocel` (`id`)
    ON DELETE CASCADE
    ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `dbparaninfo_dev`.`tbcomentario` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `carrocel_id` INT NOT NULL,
  `data` DATETIME NOT NULL,
  `associado` INT NOT NULL,
  `comentario` VARCHAR(255) NOT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_tbcomentario_carrocel_data` (`carrocel_id`, `data`),
  KEY `idx_tbcomentario_associado` (`associado`),
  CONSTRAINT `fk_tbcomentario_carrocel`
    FOREIGN KEY (`carrocel_id`)
    REFERENCES `dbparaninfo_dev`.`tbcarrocel` (`id`)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CONSTRAINT `fk_tbcomentario_associado`
    FOREIGN KEY (`associado`)
    REFERENCES `dbparaninfo_dev`.`tbassociados` (`id`)
    ON DELETE CASCADE
    ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `dbparaninfo_dev`.`tbcarrocel_like` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `carrocel_id` INT NOT NULL,
  `associado` INT NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_carrocel_like_associado` (`carrocel_id`, `associado`),
  CONSTRAINT `fk_tbcarrocel_like_carrocel`
    FOREIGN KEY (`carrocel_id`)
    REFERENCES `dbparaninfo_dev`.`tbcarrocel` (`id`)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CONSTRAINT `fk_tbcarrocel_like_associado`
    FOREIGN KEY (`associado`)
    REFERENCES `dbparaninfo_dev`.`tbAssociados` (`id`)
    ON DELETE CASCADE
    ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
