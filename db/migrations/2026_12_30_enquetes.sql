-- Execute once against the selected Paraninfo database after a verified backup.
-- tbvotos.em_branco records a deliberate blank vote; option choices remain aggregate
-- counters in tbopcoes.votos and are not linked to individual voters.

CREATE TABLE `dbparaninfo_dev`.`tbenquete` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `data` DATE NOT NULL,
  `comissao_id` INT NOT NULL,
  `titulo` VARCHAR(45) NOT NULL,
  `descricao` VARCHAR(255) NOT NULL,
  `multiplas_respostas` TINYINT(1) NOT NULL DEFAULT 0,
  `tipo_de_votacao` TINYINT UNSIGNED NOT NULL DEFAULT 0,
  `somente_staff` TINYINT(1) NOT NULL DEFAULT 0,
  `votacao_aberta` TINYINT(1) NOT NULL DEFAULT 0,
  `encerrada_por_maioria` TINYINT(1) NOT NULL DEFAULT 0,
  `inicio` DATETIME NOT NULL,
  `fim` DATETIME NOT NULL,
  `mostrar_popup` TINYINT(1) NOT NULL DEFAULT 0,
  PRIMARY KEY (`id`),
  KEY `idx_tbenquete_comissao_fim` (`comissao_id`, `fim`),
  KEY `idx_tbenquete_popup` (`comissao_id`, `votacao_aberta`, `mostrar_popup`, `inicio`, `fim`),
  CONSTRAINT `fk_tbenquete_comissao`
    FOREIGN KEY (`comissao_id`)
    REFERENCES `dbparaninfo_dev`.`tbComissao` (`id`)
    ON DELETE RESTRICT
    ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `dbparaninfo_dev`.`tbopcoes` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `enquete_id` INT NOT NULL,
  `opcao` VARCHAR(45) NOT NULL,
  `votos` INT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (`id`),
  KEY `idx_tbopcoes_enquete` (`enquete_id`),
  CONSTRAINT `fk_tbopcoes_enquete`
    FOREIGN KEY (`enquete_id`)
    REFERENCES `dbparaninfo_dev`.`tbenquete` (`id`)
    ON DELETE CASCADE
    ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `dbparaninfo_dev`.`tbvotos` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `enquete_id` INT NOT NULL,
  `associado_id` INT NOT NULL,
  `data` DATETIME NOT NULL,
  `em_branco` TINYINT(1) NOT NULL DEFAULT 0,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_tbvotos_enquete_associado` (`enquete_id`, `associado_id`),
  KEY `idx_tbvotos_associado` (`associado_id`),
  CONSTRAINT `fk_tbvotos_enquete`
    FOREIGN KEY (`enquete_id`)
    REFERENCES `tbenquete` (`id`)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CONSTRAINT `fk_tbvotos_associado`
    FOREIGN KEY (`associado_id`)
    REFERENCES `dbparaninfo_dev`.`tbAssociados` (`id`)
    ON DELETE CASCADE
    ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
