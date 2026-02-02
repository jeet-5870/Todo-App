import json
from .models import Task
from . import redis_client

def get_cached_tasks(user_id):
    """
    Handles the Cache-Aside pattern: 
    Checks Redis first, falls back to SQL if empty.
    """
    cache_key = f"user_tasks_{user_id}"
    
    # 1. Try to get data from Redis
    try:
        cached_data = redis_client.get(cache_key)
        if cached_data:
            return json.loads(cached_data)
    except Exception as e:
        # If Redis is down, don't crash the app, just log it
        print(f"Redis Cache Error: {e}")
    
    # 2. If not in Redis, get from SQL Database
    tasks = Task.query.filter_by(user_id=user_id).order_by(Task.completed.asc()).all()
    
    # 3. Convert tasks to a serializable format
    task_list = [{"id": t.id, "content": t.content, "completed": t.completed} for t in tasks]
    
    # 4. Save to Redis for 30 seconds to speed up next load
    try:
        redis_client.setex(cache_key, 30, json.dumps(task_list))
    except Exception as e:
        print(f"Redis Save Error: {e}")
    
    return task_list