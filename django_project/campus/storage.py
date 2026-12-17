"""Run legacy domain SQL and the user-information ORM on one Django transaction."""
from contextlib import contextmanager
from django.db import connections, transaction


class Result:
    def __init__(self, rows, rowcount):
        self.rows, self.rowcount = rows, rowcount

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class DjangoDomainDatabase:
    alias = 'default'

    @property
    def pg(self):
        return connections[self.alias].vendor == 'postgresql'

    def execute(self, sql, params=()):
        with connections[self.alias].cursor() as cursor:
            # Domain SQL uses ? placeholders. A literal % (e.g. in LIKE) must be doubled,
            # or PostgreSQL's driver reads it as a placeholder.
            cursor.execute(sql.replace('%', '%%').replace('?', '%s'), params)
            rows = []
            if cursor.description:
                names = [column[0] for column in cursor.description]
                rows = [dict(zip(names, row)) for row in cursor.fetchall()]
            return Result(rows, cursor.rowcount)

    @contextmanager
    def transaction(self):
        with transaction.atomic(using=self.alias):
            yield self

    def on_commit(self, fn):
        transaction.on_commit(fn, using=self.alias)

    def lock(self, db, user_id):
        suffix = ' FOR UPDATE' if self.pg else ''
        return db.execute('SELECT * FROM users WHERE id=?' + suffix, (user_id,)).fetchone()
