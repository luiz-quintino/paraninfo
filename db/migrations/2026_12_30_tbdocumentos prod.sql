-- Run once against the Paraninfo MySQL database after taking a verified backup.
-- tbAssociados.data is already DATE in the checked-in MySQL schema snapshots.

CREATE TABLE `dbparaninfo_prod`.`tbdocumentos` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `associado_id` INT NOT NULL,
  `data` DATE NOT NULL,
  `descricao` VARCHAR(45) NOT NULL,
  `arquivo` VARCHAR(100) NOT NULL,
  `ativo` TINYINT NULL DEFAULT 1,
  INDEX `fk_tbdocumentos_associado_idx` (`associado_id` ASC) INVISIBLE,
  PRIMARY KEY (`id`),
  CONSTRAINT `fk_tbdocumentos_associado`
    FOREIGN KEY (`associado_id`)
    REFERENCES `dbparaninfo_prod`.`tbassociados` (`id`)
    ON DELETE NO ACTION
    ON UPDATE NO ACTION);

START TRANSACTION;

INSERT INTO `dbparaninfo_prod`.`tbdocumentos` (`associado_id`, `data`, `descricao`, `arquivo`, `ativo`)
SELECT a.`id`, a.`data`, 'identidade', a.`foto_identidade`, 1
FROM `dbparaninfo_prod`.`tbAssociados` a
WHERE a.`foto_identidade` IS NOT NULL
  AND TRIM(a.`foto_identidade`) <> '';

INSERT INTO `dbparaninfo_prod`.`tbdocumentos` (`associado_id`, `data`, `descricao`, `arquivo`, `ativo`)
SELECT a.`id`, a.`data`, 'endereco', a.`foto_endereco`, 1
FROM `dbparaninfo_prod`.`tbAssociados` a
WHERE a.`foto_endereco` IS NOT NULL
  AND TRIM(a.`foto_endereco`) <> '';

COMMIT;

ALTER TABLE `tbAssociados`
  DROP COLUMN `foto_identidade`,
  DROP COLUMN `foto_endereco`;
