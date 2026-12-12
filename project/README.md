# Сервис модерации объявлений

Все команды выполняются из `project/`. Нужны Python 3.11+ и Docker Compose v2.
В PyCharm выберите интерпретатор проекта и откройте Terminal с активным виртуальным окружением.

## Установка

```bash
python -m pip install -r requirements.txt
python -m pip install --no-deps yandex-pgmigrate==1.0.13
docker compose up -d --wait
pgmigrate -d db -t latest migrate
```

Драйвер `psycopg2-binary`, PyYAML и sqlparse уже установлены из `requirements.txt`.
Флаг `--no-deps` позволяет избежать сборки второй копии psycopg2 из исходников.

## Запуск

```bash
python -m uvicorn main:app --reload
```

Документация и форма для запросов — [Swagger UI](http://127.0.0.1:8000/docs).

## API

Для POST нужен `Content-Type: application/json`.

`POST /predict` принимает данные объявления и продавца.

```json
{
  "seller_id": 1,
  "is_verified_seller": false,
  "item_id": 10,
  "name": "Стол",
  "description": "Из дуба",
  "category": 2,
  "images_qty": 0
}
```

`POST /simple_predict` принимает только `{"item_id": 10}`. Данные объявления
и его продавца берутся из PostgreSQL одним запросом с JOIN.

Обе ручки возвращают `true`, если объявление можно публиковать, и `false`,
если есть нарушение. Подтверждённым продавцам разрешена публикация любых
объявлений, остальным нужно хотя бы одно изображение.

Идентификатор для поиска в БД — целое число от 1 до 2147483647.
При ошибке валидации сервис отвечает 400, при отсутствии записи — 404.

## Проверка

Сначала откройте psql в контейнере с PostgreSQL.

```bash
docker compose exec postgres psql -U postgres -d hw
```

Вставьте в psql запрос и используйте возвращённый `id` для запросов в Swagger UI.
Для выхода из psql введите `\q`.

```sql
WITH seller AS (
    INSERT INTO users (first_name, last_name) VALUES ('Ivan', 'Petrov')
    RETURNING id
)
INSERT INTO items (seller_id, name, description, category, images_qty)
SELECT id, 'Table', 'Oak', 2, 0 FROM seller
RETURNING id;
```

Для этого объявления `/simple_predict` вернёт `false`.

```bash
python -m pytest -q
```

Для тестов нужен запущенный PostgreSQL. Фикстуры применяют SQL из миграций
в отдельных временных схемах и удаляют их после проверок.
