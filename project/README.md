# Модерация объявлений

Сервис поддерживает синхронную и фоновую проверку объявлений. Подтверждённым
продавцам разрешена публикация любых объявлений. Остальным требуется хотя бы
одно изображение.

## Подготовка окружения

Нужны Python 3.11+, Docker с Compose v2 и Bash. Рабочий каталог для всех
команд — `project/`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install --no-deps yandex-pgmigrate==1.0.13

docker compose up -d --wait
pgmigrate -d db -t latest migrate
sh docker/redpanda/create_topics.sh
```

Зависимости `pgmigrate`, включая `psycopg2-binary`, уже указаны в
`requirements.txt`. Флаг `--no-deps` позволяет избежать сборки `psycopg2` из исходников.

Compose запускает PostgreSQL на порту `5435`, Redpanda на `9092` и
[Redpanda Console](http://localhost:8080) на `8080`. Скрипт создаёт топики
`moderation.requests` (3 партиции) и `moderation.requests.dlq` (1 партиция).

## Запуск

Для каждого процесса нужен отдельный терминал в `project/` с активным
окружением (`source .venv/bin/activate`).

| Процесс          | Команда                            |
|------------------|------------------------------------|
| API              | `python -m uvicorn main:app`       |
| Outbox relay     | `python -m jobs.outbox_relay`      |
| Воркер модерации | `python -m jobs.moderation_worker` |

[Swagger UI](http://127.0.0.1:8000/docs) содержит схемы запросов и ответов.

## Проверка фоновой модерации

Пример создаёт объявление без изображений у неподтверждённого продавца.
Команды выполняются последовательно в одном терминале с активным окружением.

```bash
item_id=$(docker compose exec -T postgres psql -U postgres -d hw -qAt -v ON_ERROR_STOP=1 <<'SQL'
WITH seller AS (
    INSERT INTO users (first_name, last_name, is_verified)
    VALUES ('Ivan', 'Petrov', false)
    RETURNING id
)
INSERT INTO items (seller_id, name, description, category, images_qty)
SELECT id, 'Table', 'Oak', 2, 0 FROM seller
RETURNING id;
SQL
)

api=http://127.0.0.1:8000
body=$(printf '{"item_id":%s}' "$item_id")
curl -fsS -H 'Content-Type: application/json' -d "$body" "$api/simple_predict"
echo
task=$(curl -fsS -H 'Content-Type: application/json' -d "$body" "$api/async_predict")
echo "$task"
task_id=$(echo "$task" | python -c 'import json, sys; print(json.load(sys.stdin)["task_id"])')
curl -fsS "$api/moderation_result/$task_id"
```

- `POST /simple_predict` вернёт `false`. Как и в `POST /predict`, это означает запрет публикации.
- `POST /async_predict` сразу вернёт `task_id` и статус `pending`.
- `GET /moderation_result/{task_id}` после обработки вернёт `status: "completed"`,
  `is_violation: true` и `error_message: null`. Если статус ещё `pending`,
  достаточно повторить последнюю команду. При статусе `failed` причина указана в `error_message`.

Некорректный идентификатор даёт HTTP 400, отсутствующее объявление или задача — HTTP 404.

## Доставка событий

API сохраняет задачу и событие в `outbox` в одной транзакции. Relay публикует событие
с ключом `item_id` и заполняет `published_at` после подтверждения от Kafka.
При недоступности брокера события остаются в PostgreSQL до следующей попытки.

Воркер сохраняет `event_id` и результат в одной транзакции. Пока `event_id` хранится в
`processed_events`, повторная доставка не запускает предсказание заново. Для временных
ошибок предусмотрено до трёх попыток с экспоненциальной задержкой и jitter. При постоянной ошибке
или исчерпании попыток воркер переводит задачу в `failed` и отправляет сообщение
в DLQ. Offset подтверждается только после успешной обработки или сохранения
ошибки и отправки в DLQ.

## Масштабирование и остановка воркера

Для запуска трёх воркеров команда `python -m jobs.moderation_worker` выполняется
в трёх отдельных терминалах. Все процессы входят в группу `moderation-worker`.
У каждого свой `client_id` вида `worker-<PID>`. После балансировки каждому
процессу назначается одна из трёх партиций топика `moderation.requests`.

На скриншоте партиция `0` назначена `worker-962961`, партиция `1` — `worker-963178`,
партиция `2` — `worker-963489`. Группа находится в состоянии `Stable`,
отставание по всем трём партициям равно нулю.

![Распределение партиций moderation.requests в группе moderation-worker](figures/moderation-workers.webp)

**Сохранится ли порядок задач одного объявления?** Да, в порядке записи
событий в Kafka. Relay использует строковое значение `item_id` как ключ.
При неизменном числе партиций события с одинаковым ключом попадают в одну
партицию. В группе её читает один воркер, который обрабатывает сообщения
последовательно, включая повторные попытки. Порядок параллельных HTTP-запросов
может отличаться от порядка публикации событий.

При `SIGTERM` или `SIGINT` воркер прекращает брать новые сообщения, завершает
текущую обработку и подтверждает offset. Затем он закрывает consumer и producer
и выходит с кодом `0`. Если обработка или отправка в DLQ не завершилась,
offset остаётся неподтверждённым для повторной доставки.

## Аудит и перезапуск

При перезапуске сразу после ответа `/predict` или `/simple_predict` запись в
`logs/predictions.jsonl` может потеряться, поскольку `BackgroundTasks` хранит
задачу в памяти процесса. Для фоновой модерации API сохраняет задачу и событие
в PostgreSQL до ответа клиенту, поэтому после перезапуска обработка может продолжиться.

## Задачи по расписанию

В [`jobs/crontab.example`](jobs/crontab.example) приведены обе записи cron.
Перед установкой через `crontab -e` нужны каталог `logs/` и абсолютные пути
к проекту, интерпретатору и логам.

### Мониторинг

Монитор запускается каждые пять минут. Та же команда подходит для разовой
проверки в Linux или WSL.

```bash
python -m jobs.moderation_monitor
```

Первый запуск создаёт каталог `logs/`. Блокировка `fcntl.flock` исключает
параллельные запуски монитора.

В `logs/moderation_monitor.log` монитор записывает число задач в `pending`,
число неотправленных событий в `outbox`, возраст старейшей записи в каждой
очереди и число задач со статусом `failed` за последний час.
Если задача ожидает дольше 10 минут, монитор выставляет `alert: true`.
При недоступности БД он записывает `ok: false` и причину ошибки.

### Очистка outbox

Ежедневно в 03:15 скрипт удаляет из `outbox` события, опубликованные более
24 часов назад, и из `processed_events` записи старше семи дней.
Срок для `outbox` отсчитывается от `published_at`. Неопубликованные события
сохраняются независимо от даты создания.

```bash
python -m jobs.outbox_cleanup
```

Скрипт получает блокировку PostgreSQL через `pg_try_advisory_lock`.
Если другой экземпляр уже выполняет очистку, новый сразу выходит. Обе таблицы
очищаются в одной транзакции. Блокировка снимается и при откате.

## Тесты

Для тестов нужен только PostgreSQL. Фикстуры создают и удаляют отдельные схемы БД.
Kafka producer и consumer заменены моками.

```bash
docker compose up -d --wait postgres
python -m pytest -q
```
