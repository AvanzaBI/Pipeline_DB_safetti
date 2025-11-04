CREATE TABLE IF NOT EXISTS seguimiento_procesos_lotes_vigentes (
    Numlote VARCHAR(20),
    FechaCorte DATE,
    Ref VARCHAR(20),
    Total INT,
    Proceso VARCHAR(100),
    `Salida a Proceso` VARCHAR(3),
    col VARCHAR(60),
    refext VARCHAR(60),
    Planta VARCHAR(100),
    `Cant de Salidas` INT,
    `Entrada de Proceso` VARCHAR(3),
    fecha_operacion DATE
) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;