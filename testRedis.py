import os
import redis
from dotenv import load_dotenv

load_dotenv()

def test_connections():
    print("--- 🔍 Starting Connection Test ---")
    
    # 1. Test Redis
    redis_url = os.getenv('REDIS_URL')
    try:
        r = redis.from_url(redis_url)
        r.set('test_key', 'Success!', ex=10) # Set a key for 10 seconds
        print(f"✅ REDIS: Connected! (Value: {r.get('test_key').decode('utf-8')})")
    except Exception as e:
        print(f"❌ REDIS: Failed. Error: {e}")

    # 2. Test SQL (PostgreSQL)
    db_url = os.getenv('DATABASE_URL')
    try:
        # Simple check for URI format
        if "postgresql" in db_url or "postgres" in db_url:
            print("✅ SQL: DATABASE_URL format recognized.")
        else:
            print("⚠️ SQL: DATABASE_URL doesn't look like Postgres.")
    except Exception as e:
        print(f"❌ SQL: Failed. Error: {e}")

if __name__ == "__main__":
    test_connections()