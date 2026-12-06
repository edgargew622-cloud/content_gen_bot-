# TikTok Integration Setup Guide

Этот бот теперь поддерживает автоматическую публикацию контента в TikTok! 🎵

## Два режима публикации

### 1. API режим (Рекомендуется) 🚀

Использует TikTok Business API для прямой публикации. Более надежно и масштабируемо.

**Требования:**
- TikTok Business Account
- TikTok Creator Marketplace доступ
- OAuth2 приложение в TikTok Developer Center

**Шаги настройки:**

1. **Зарегистрируйте приложение в TikTok Developer Center:**
   - Перейдите на https://developer.tiktok.com
   - Создайте новое приложение
   - Выберите тип: "Web Application"
   - Установите redirect URI: `http://localhost:8000/callback` (для разработки)

2. **Получите Access Token:**
   - Используйте OAuth2 flow для получения authorization code
   - Обменяйте code на access token
   - Токен даст вам права на публикацию видео

3. **Обновите `.env` файл:**

```bash
TIKTOK_ENABLED=true
TIKTOK_USE_WEB=false
TIKTOK_ACCESS_TOKEN=your_access_token_here
TIKTOK_VIDEO_ACCOUNT_ID=your_account_id
```

#### Получение Access Token (пример на Python):

```python
import requests

# Параметры приложения
CLIENT_ID = "your_client_id"
CLIENT_SECRET = "your_client_secret"
REDIRECT_URI = "http://localhost:8000/callback"

# 1. Пользователь переходит по ссылке для авторизации:
auth_url = f"https://www.tiktok.com/v1/oauth/authorize?client_id={CLIENT_ID}&response_type=code&scope=user.info.basic,video.upload&redirect_uri={REDIRECT_URI}"
print(f"Перейдите по ссылке: {auth_url}")

# 2. Получаете authorization code из callback
auth_code = "..."  # код из URL после редиректа

# 3. Обмениваете код на токен
token_response = requests.post(
    "https://open.tiktok.com/v1/oauth/token/",
    data={
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "code": auth_code,
        "grant_type": "authorization_code",
        "redirect_uri": REDIRECT_URI,
    }
)

token_data = token_response.json()
access_token = token_data["access_token"]
print(f"Access Token: {access_token}")
```

---

### 2. Web режим (Резервный) 🌐

Если TikTok API не доступна, используйте браузер-автоматизацию (требует `playwright`).

**Требования:**
- Установленная библиотека `playwright`
- Credentials TikTok аккаунта

**Установка:**

```bash
pip install playwright
playwright install chromium
```

**Обновите `.env` файл:**

```bash
TIKTOK_ENABLED=true
TIKTOK_USE_WEB=true
TIKTOK_USERNAME=your_tiktok_username
TIKTOK_PASSWORD=your_tiktok_password
```

**⚠️ Важно:** Web режим требует интерактивного входа и может быть заблокирован двухфакторной аутентификацией. Рекомендуется использовать API режим.

---

## Установка зависимостей

```bash
# Для API режима достаточно существующих зависимостей
pip install -r requirements.txt

# Для Web режима добавить:
pip install playwright
playwright install chromium
```

---

## Как это работает

1. **Генерация контента:**
   - Бот генерирует текстовый контент через AI (DeepSeek, OpenAI, OpenRouter)
   - Опционально генерирует изображение (DALL-E, Midjourney и т.д.)

2. **Публикация в TikTok:**
   - После публикации в Telegram → автоматически публикуется в TikTok
   - Текст форматируется для TikTok (2200 символов макс)
   - Изображение используется как обложка (если доступно)
   - Автоматически добавляется footer: "✨ Контент сгенерирован с помощью AI"

3. **Логирование:**
   - Все попытки публикации логируются в `logs/bot.log`
   - Ошибки отправляются администратору в Telegram

---

## Примеры использования

### Параллельная публикация во все платформы:

```bash
# .env
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHANNEL_ID=@my_channel

FB_ENABLED=true
FB_PAGE_ACCESS_TOKEN=...

TIKTOK_ENABLED=true
TIKTOK_ACCESS_TOKEN=...
TIKTOK_VIDEO_ACCOUNT_ID=...
```

Теперь каждый созданный пост автоматически публикуется в:
- ✅ Telegram канал
- ✅ Facebook страница  
- ✅ TikTok аккаунт

### Только TikTok:

```bash
# .env
TELEGRAM_BOT_TOKEN=...
FB_ENABLED=false
TIKTOK_ENABLED=true
TIKTOK_ACCESS_TOKEN=...
TIKTOK_VIDEO_ACCOUNT_ID=...
```

---

## Troubleshooting

### "TikTok API ошибка: Invalid access token"

- ✅ Проверьте что токен не истек (токены действуют обычно 1 месяц)
- ✅ Переиспользуйте OAuth2 flow для получения нового токена
- ✅ Проверьте что имеют права: `video.upload`, `user.info.basic`

### "TikTok API ошибка: Rate limit exceeded"

- ✅ TikTok имеет лимиты: ~50 публикаций в день для одного аккаунта
- ✅ Подождите перед новой попыткой
- ✅ Используйте `SCHEDULE_HOURS=9,13,18` для распределения публикаций

### Web режим не работает

- ✅ Убедитесь что `playwright` установлен: `pip install playwright`
- ✅ Скачайте браузер: `playwright install chromium`
- ✅ Проверьте интернет-соединение
- ✅ 2FA может заблокировать автоматический вход - отключите временно или используйте API

---

## API Endpoint Reference

```
POST /api/v1/post/publish/
Authorization: Bearer {access_token}
Content-Type: application/json

{
  "text": "Текст поста...",
  "hashtags": ["#тег1", "#тег2"]
}
```

---

## Credits

- TikTok API Docs: https://developers.tiktok.com/
- Playwright: https://playwright.dev/python/
- aiohttp: https://docs.aiohttp.org/

---

**Версия:** 1.0  
**Обновлено:** 2026-04-03
