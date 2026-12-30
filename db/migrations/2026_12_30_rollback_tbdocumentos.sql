-- Run only to restore the legacy tbAssociados columns.
-- The new tbdocumentos records are intentionally retained.

ALTER TABLE `tbAssociados`
  ADD COLUMN `foto_identidade` varchar(255) DEFAULT NULL,
  ADD COLUMN `foto_endereco` varchar(255) DEFAULT NULL;

UPDATE `tbAssociados` a
SET
  a.`foto_identidade` = (
    SELECT d.`arquivo`
    FROM `tbdocumentos` d
    WHERE d.`associado_id` = a.`id`
      AND d.`descricao` = 'identidade'
      AND d.`ativo` = 1
    ORDER BY d.`id` DESC
    LIMIT 1
  ),
  a.`foto_endereco` = (
    SELECT d.`arquivo`
    FROM `tbdocumentos` d
    WHERE d.`associado_id` = a.`id`
      AND d.`descricao` = 'endereco'
      AND d.`ativo` = 1
    ORDER BY d.`id` DESC
    LIMIT 1
  );
