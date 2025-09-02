import os
import logging
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import Updater, CommandHandler, MessageHandler, Filters, CallbackContext
import psycopg2
from datetime import datetime
import pandas as pd
from io import BytesIO

# ===== НАСТРОЙКИ (получаем из переменных окружения) =====
TOKEN = os.environ['TOKEN']
ADMIN_ID = int(os.environ['ADMIN_ID'])
DATABASE_URL = os.environ['DATABASE_URL']

# Определяем напитки и их фиксированный объем
DRINKS = {
    "Виски (50 мл)": 50,
    "Пиво (0.5 л)": 0.5,
    "Вино (150 мл)": 150,
    "Водка (50 мл)": 50,
    "Шот (40 мл)": 40,
}

# ===== ПОДКЛЮЧЕНИЕ К БАЗЕ ДАННЫХ (PostgreSQL на Railway) =====
def get_db_connection():
    conn = psycopg2.connect(DATABASE_URL, sslmode='require')
    return conn

def init_db():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute('''
        CREATE TABLE IF NOT EXISTS consumption (
            id SERIAL PRIMARY KEY,
            user_id INTEGER,
            username TEXT,
            first_name TEXT,
            drink TEXT,
            amount REAL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    cur.close()
    conn.close()

# ===== КЛАВИАТУРА =====
def get_main_keyboard():
    keyboard = [[drink] for drink in DRINKS.keys()]
    keyboard.append(["/my_stats", "/report"])
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

# ===== КОМАНДЫ =====
def start(update: Update, context: CallbackContext):
    init_db()
    update.message.reply_text(
        "Привет! Выбери напиток, который ты выпил(а):",
        reply_markup=get_main_keyboard()
    )

def handle_drink(update: Update, context: CallbackContext):
    user = update.effective_user
    user_choice = update.message.text

    if user_choice in DRINKS:
        amount = DRINKS[user_choice]
        drink_name = user_choice.split(' (')[0]  # Извлекаем чистое название напитка

        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO consumption (user_id, username, first_name, drink, amount) VALUES (%s, %s, %s, %s, %s)",
            (user.id, user.username, user.first_name, drink_name, amount)
        )
        conn.commit()
        cur.close()
        conn.close()

        update.message.reply_text(f"Записал: {user_choice} для {user.first_name}!", reply_markup=get_main_keyboard())

def my_stats(update: Update, context: CallbackContext):
    """Показывает статистику текущего пользователя"""
    user = update.effective_user
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT drink, SUM(amount) FROM consumption WHERE user_id = %s GROUP BY drink",
        (user.id,)
    )
    stats = cur.fetchall()
    cur.close()
    conn.close()

    if not stats:
        update.message.reply_text("За тебя пока ничего не записано.")
        return

    message = f"Твоя статистика, {user.first_name}:\n"
    for drink, total in stats:
        message += f"- {drink}: {total} мл\n"

    update.message.reply_text(message)

def report(update: Update, context: CallbackContext):
    """Генерирует отчет в виде Excel-файла и отправляет админу"""
    if update.effective_user.id != ADMIN_ID:
        update.message.reply_text("Недостаточно прав.")
        return

    conn = get_db_connection()
    # Создаем SQL-запрос для получения данных
    query = """
        SELECT first_name, drink, SUM(amount) as total_amount
        FROM consumption
        GROUP BY user_id, first_name, drink
        ORDER BY first_name
    """
    df = pd.read_sql_query(query, conn)
    conn.close()

    if df.empty:
        update.message.reply_text("Нет данных для отчета.")
        return

    # Создаем сводную таблицу для удобства
    pivot_df = df.pivot_table(index='first_name', columns='drink', values='total_amount', aggfunc='sum', fill_value=0)
    
    # Создаем Excel-файл в памяти
    output = BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        pivot_df.to_excel(writer, sheet_name='Отчет за месяц')
    output.seek(0)

    # Отправляем файл админу
    context.bot.send_document(
        chat_id=ADMIN_ID,
        document=output,
        filename=f'alcohol_report_{datetime.now().strftime("%Y-%m")}.xlsx',
        caption="Отчет за месяц."
    )
    update.message.reply_text("Отчет отправлен вам в личные сообщения!")

def main():
    # Создаем Updater и передаем ему токен
    updater = Updater(TOKEN)
    dp = updater.dispatcher

    # Добавляем обработчики команд
    dp.add_handler(CommandHandler("start", start))
    dp.add_handler(CommandHandler("my_stats", my_stats))
    dp.add_handler(CommandHandler("report", report))
    # Добавляем обработчик текстовых сообщений (нажатий на кнопки)
    dp.add_handler(MessageHandler(Filters.text & ~Filters.command, handle_drink))

    # Запускаем бота
    updater.start_polling()
    updater.idle()

if __name__ == '__main__':
    main()
