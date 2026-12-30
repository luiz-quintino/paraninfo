from decouple import config
from django.contrib.messages import constants as messages
from django.core.exceptions import ImproperlyConfigured

from pathlib import Path

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = config('SECRET_KEY')

# Used to paint the title in red to identify the development enviroment
DEVELOPMENT_ENVIRONMENT = config('DEVELOPMENT', default=False, cast=bool)

PRODUCTION = config('PRODUCTION', default=not DEVELOPMENT_ENVIRONMENT, cast=bool)
DEBUG = config('DEBUG', default=False, cast=bool)
if PRODUCTION and DEBUG:
    raise ImproperlyConfigured('DEBUG must be False when PRODUCTION is True.')

if PRODUCTION:   
    ALLOWED_HOSTS = ['187.77.243.54', 
                     'paraninfo.com.br',
                     'www.paraninfo.com.br'
    ]
else:                # Development
    ALLOWED_HOSTS = ['187.77.243.54', 
                     '127.0.0.1', 
                     'localhost',
                     'dev.paraninfo.com.br'
    ]

SESSION_COOKIE_SECURE = PRODUCTION or config('SESSION_COOKIE_SECURE', default=False, cast=bool)
CSRF_COOKIE_SECURE = PRODUCTION or config('CSRF_COOKIE_SECURE', default=False, cast=bool)


# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "credential",
    "users",
    "email_app",
    "home",
    "paraninfo_admin",
    "transaction",
    "balance",
    "closing_jobs",
    "products",
    "certificate",
    "carrocel",
    "enquetes",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    'home.middleware.PersistentUserDataMiddleware',  # Middleware home para comissao e uuid
]

ROOT_URLCONF = "_paraninfo.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            BASE_DIR / "templates",
            BASE_DIR / "_paraninfo/templates",
            BASE_DIR / "users/templates",
            BASE_DIR / "email_app/templates",
            BASE_DIR / "paraninfo_admin/templates",
            BASE_DIR / "home/templates",
            BASE_DIR / "transaction/templates",
            BASE_DIR / "balance/templates",
            BASE_DIR / "products/templates",
            BASE_DIR / "carrocel/templates",
                ],  # Diretório para templates personalizados
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "context_processors.development_environment",
            ],
        },
    },
]

WSGI_APPLICATION = "_paraninfo.wsgi.application"

MESSAGE_TAGS = {
    messages.DEBUG: 'debug',
    messages.INFO:  'info',
    messages.SUCCESS: 'success',
    messages.WARNING: 'warning',
    messages.ERROR: 'error',
}

# Database
# https://docs.djangoproject.com/en/5.2/ref/settings/#databases


DATABASES = {
    'default': {
        'ENGINE'    : 'django.db.backends.mysql',
        'NAME'      : config('DB_NAME'),
        'USER'      : config('DB_USER'),
        'PASSWORD'  : config('DB_PASSWORD'),
        'HOST'      : config('DB_HOST'),
        'PORT'      : config('DB_PORT', cast=int),
        'OPTIONS'   : {
                        'charset': 'utf8mb4',
        },
    }
}

# Envio de e-mails via Hostinger Email
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = 'smtp.hostinger.com'
EMAIL_PORT = config('EMAIL_PORT') # SMTP SSL
EMAIL_USE_TLS = False
EMAIL_USE_SSL = True # Importante: porta 465 = SSL
EMAIL_HOST_USER = config('EMAIL_ADDRESS') # seu e-mail Hostinger
EMAIL_HOST_PASSWORD = config('EMAIL_PASSWORD') # senha dessa caixa de e-mail
DEFAULT_FROM_EMAIL = config('EMAIL_SENDER') # remetente padrão


# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = "pt-br"

TIME_ZONE = "America/Sao_Paulo"

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = '/static/'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / "media"
# A análise de movimentações envia vários campos por linha; mantém um limite finito
# acima do padrão do Django para permitir lotes maiores sem aceitar POST ilimitado.
DATA_UPLOAD_MAX_NUMBER_FIELDS = 10000
JS_URL = '/js/'

# Diretório de saída gerado por collectstatic; não deve conter arquivos-fonte.
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [
    BASE_DIR / "static_src/css/",
    BASE_DIR / "static_src/icons/",
    BASE_DIR / "static_src/js/",
    BASE_DIR / "static_src/logos/",
    BASE_DIR / "static_src/media/",
    BASE_DIR / "static_src/misc/",
    ]


RESOURCES_ROOT = BASE_DIR / "resources"

# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Configurações adicionais
LOGIN_URL = '/credential/login/'         # Caminho da sua página de login
LOGIN_REDIRECT_URL = 'home'   # Redirecionar após login
LOGOUT_REDIRECT_URL = 'home'  # Redirecionar após logout

# Mensagem personalizada para redirecionamento
from django.contrib.messages import constants as messages

MESSAGE_STORAGE = 'django.contrib.messages.storage.session.SessionStorage'
MESSAGE_TAGS = {
    messages.ERROR: 'alert-error',
    messages.SUCCESS: 'alert-success',
    messages.INFO: 'alert-info',
}

# Configuração de sessões
SESSION_ENGINE = 'django.contrib.sessions.backends.db'  # Usa o banco de dados para armazenar sessões
SESSION_COOKIE_NAME = 'sessionid'  # Nome do cookie de sessão
SESSION_EXPIRE_AT_BROWSER_CLOSE = True  # Sessão expira ao fechar o navegador
SESSION_COOKIE_AGE = 900 if PRODUCTION else 3600  # Tempo de vida da sessão em segundos (1 h ou 15min)
SESSION_SAVE_EVERY_REQUEST = True  # Salva a sessão a cada requisição