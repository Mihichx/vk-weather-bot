import os
import random
import vk_api
from dotenv import load_dotenv
from vk_api.bot_longpoll import VkBotEventType, VkBotLongPoll

load_dotenv()

token = os.getenv("VK_TOKEN")
group_id = int(os.getenv("GROUP_ID"))

bot = vk_api.VkApi(token=token)
bot_api = bot.get_api()
longpoll = VkBotLongPoll(bot, group_id)


def send_message(user_id, text):
    message = {
        "user_id": user_id,
        "message": text,
        "random_id": random.randint(1, 10**9),
    }
    bot.method("messages.send", message)


print("Бот запущен...")

for event in longpoll.listen():
    if event.type == VkBotEventType.MESSAGE_NEW:
        message_text = event.object.message["text"].lower()
        id = event.object.message["from_id"]

        if message_text == "hello":
            send_message(id, "Hello")
        else:
            send_message(id, "Hello World")
