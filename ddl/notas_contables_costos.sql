CREATE TABLE IF NOT EXISTS notas_contables_costos (
    TipoDocumento VARCHAR(10),
    `Texto483` VARCHAR(255),
    NComprobante VARCHAR(30),
    `Texto457` VARCHAR(255),
    `Texto455` VARCHAR(255),
    `CuentaPuc` VARCHAR(20),
    CedulaoNit VARCHAR(30),
    Debito DECIMAL(15,2),
    Credito DECIMAL(15,2),
    DetalleCuenta VARCHAR(255),
    Fecha DATE,
    `Texto481` VARCHAR(255)
) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;