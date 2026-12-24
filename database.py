import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

load_dotenv()


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row,
                           options="-c timezone=Asia/Krasnoyarsk")
