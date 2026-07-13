-- ============================================================================
-- Шаг 1: Добавить колонку moysklad_shift_id (если ещё не добавлена через ORM)
-- ============================================================================
ALTER TABLE sales_shifts
ADD COLUMN IF NOT EXISTS moysklad_shift_id VARCHAR(255);

-- ============================================================================
-- Шаг 2: Удаление дубликатов по moysklad_shift_id
-- Оставляет для каждого moysklad_shift_id только одну запись с минимальным id
-- ============================================================================
DELETE FROM sales_shifts
WHERE id IN (
    SELECT id FROM (
        SELECT
            id,
            ROW_NUMBER() OVER (
                PARTITION BY moysklad_shift_id
                ORDER BY id ASC
            ) AS rn
        FROM sales_shifts
        WHERE moysklad_shift_id IS NOT NULL
    ) AS ranked
    WHERE ranked.rn > 1
);

-- ============================================================================
-- Шаг 3: Удалить старый некорректный индекс если существует
-- ============================================================================
DROP INDEX IF EXISTS uq_moysklad_shift_per_point_per_day;

-- ============================================================================
-- Шаг 4: Создать новый уникальный частичный индекс
-- ============================================================================
CREATE UNIQUE INDEX IF NOT EXISTS uq_moysklad_shift_per_point
    ON sales_shifts (point_id, moysklad_shift_id)
    WHERE user_id IS NULL AND moysklad_shift_id IS NOT NULL;

-- ============================================================================
-- Шаг 5: Проверка — дубликатов быть не должно
-- ============================================================================
SELECT
    moysklad_shift_id,
    COUNT(*) AS cnt
FROM sales_shifts
WHERE moysklad_shift_id IS NOT NULL
GROUP BY moysklad_shift_id
HAVING COUNT(*) > 1;