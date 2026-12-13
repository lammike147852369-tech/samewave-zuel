"""Add student_credentials table for Student ID + password authentication."""
from django.db import migrations

SQL = """
CREATE TABLE IF NOT EXISTS student_credentials (
 user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 student_id TEXT NOT NULL UNIQUE,
 password_hash TEXT NOT NULL,
 updated_at INTEGER NOT NULL
);
"""


class Migration(migrations.Migration):
    dependencies = [('campus', '0012_square_videos')]
    operations = [migrations.RunSQL(SQL, reverse_sql=migrations.RunSQL.noop)]
