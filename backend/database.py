import logging
from backend.config import DATABASE_URL, decrypt_password, encrypt_password

class BackendDatabase:
    def __init__(self, dsn: str | None = None):
        self.dsn = dsn
        self.is_postgres = bool(dsn)
        self.pool = None
        self.db_path = "bot_database.db"

    async def connect(self):
        if self.pool is not None:
            return
        if self.is_postgres:
            import asyncpg
            dsn = self.dsn
            if dsn.startswith("postgres://"):
                dsn = dsn.replace("postgres://", "postgresql://", 1)
            self.pool = await asyncpg.create_pool(dsn, min_size=1, max_size=10)
            try:
                async with self.pool.acquire() as conn:
                    await conn.execute("""
                        CREATE TABLE IF NOT EXISTS platform_rates (
                            platform      VARCHAR(20) PRIMARY KEY,
                            rate_per_1000 NUMERIC(10,2) NOT NULL DEFAULT 50.00,
                            updated_at    TIMESTAMP NOT NULL DEFAULT NOW()
                        );
                        CREATE TABLE IF NOT EXISTS app_settings (
                            key        VARCHAR(50) PRIMARY KEY,
                            value      TEXT NOT NULL,
                            updated_at TIMESTAMP NOT NULL DEFAULT NOW()
                        );
                        INSERT INTO platform_rates (platform, rate_per_1000)
                        VALUES 
                            ('youtube', 60.00),
                            ('tiktok', 60.00),
                            ('twitter', 45.00),
                            ('instagram', 40.00),
                            ('facebook', 40.00)
                        ON CONFLICT (platform) DO NOTHING;

                        DO $$ 
                        BEGIN 
                            IF NOT EXISTS (
                                SELECT 1 FROM information_schema.columns 
                                WHERE table_name='social_accounts' AND column_name='status'
                            ) THEN 
                                ALTER TABLE social_accounts ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'approved';
                            END IF; 
                            IF NOT EXISTS (
                                SELECT 1 FROM information_schema.columns 
                                WHERE table_name='submissions' AND column_name='payment_status'
                            ) THEN 
                                ALTER TABLE submissions ADD COLUMN payment_status VARCHAR(20) NOT NULL DEFAULT 'pending';
                            END IF; 
                            IF NOT EXISTS (
                                SELECT 1 FROM information_schema.columns 
                                WHERE table_name='submissions' AND column_name='paid_at'
                            ) THEN 
                                ALTER TABLE submissions ADD COLUMN paid_at TIMESTAMP NULL;
                            END IF; 
                            IF NOT EXISTS (
                                SELECT 1 FROM information_schema.columns 
                                WHERE table_name='users' AND column_name='current_username'
                            ) THEN 
                                ALTER TABLE users ADD COLUMN current_username VARCHAR(64) DEFAULT NULL;
                            END IF; 
                            IF NOT EXISTS (
                                SELECT 1 FROM information_schema.columns 
                                WHERE table_name='users' AND column_name='username_changed_at'
                            ) THEN 
                                ALTER TABLE users ADD COLUMN username_changed_at TIMESTAMP NULL;
                            END IF; 
                        END $$;
                    """)
            except Exception as e:
                logging.info(f"Backend platform rates init note: {e}")
            logging.info("Backend connected to PostgreSQL database.")
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute("""
                    CREATE TABLE IF NOT EXISTS platform_rates (
                        platform      TEXT PRIMARY KEY,
                        rate_per_1000 REAL NOT NULL DEFAULT 50.0,
                        updated_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                """)
                await db.execute("""
                    CREATE TABLE IF NOT EXISTS app_settings (
                        key        TEXT PRIMARY KEY,
                        value      TEXT NOT NULL,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                """)
                await db.execute("""
                    INSERT OR IGNORE INTO platform_rates (platform, rate_per_1000)
                    VALUES 
                        ('youtube', 60.0),
                        ('tiktok', 60.0),
                        ('twitter', 45.0),
                        ('instagram', 40.0),
                        ('facebook', 40.0);
                """)
                async with db.execute("PRAGMA table_info(social_accounts)") as cur:
                    columns = [row[1] for row in await cur.fetchall()]
                    if "status" not in columns:
                        await db.execute("ALTER TABLE social_accounts ADD COLUMN status TEXT DEFAULT 'approved'")
                async with db.execute("PRAGMA table_info(submissions)") as cur:
                    columns = [row[1] for row in await cur.fetchall()]
                    if "payment_status" not in columns:
                        await db.execute("ALTER TABLE submissions ADD COLUMN payment_status TEXT DEFAULT 'pending'")
                    if "paid_at" not in columns:
                        await db.execute("ALTER TABLE submissions ADD COLUMN paid_at TIMESTAMP DEFAULT NULL")
                async with db.execute("PRAGMA table_info(users)") as cur:
                    columns = [row[1] for row in await cur.fetchall()]
                    if "current_username" not in columns:
                        await db.execute("ALTER TABLE users ADD COLUMN current_username TEXT DEFAULT NULL")
                    if "username_changed_at" not in columns:
                        await db.execute("ALTER TABLE users ADD COLUMN username_changed_at TIMESTAMP DEFAULT NULL")
                await db.commit()
            logging.info("Backend using SQLite fallback.")

    async def close(self):
        if self.is_postgres and self.pool:
            await self.pool.close()

    # --- STATS ---
    async def get_stats(self) -> dict:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow("""
                    SELECT
                        (SELECT COUNT(*) FROM users) AS total_users,
                        (SELECT COUNT(*) FROM submissions) AS total_submissions,
                        (SELECT COUNT(*) FROM submissions WHERE status = 'pending') AS pending_submissions,
                        (SELECT COUNT(*) FROM submissions WHERE status = 'under_review') AS under_review_submissions,
                        (SELECT COUNT(*) FROM submissions WHERE status = 'approved') AS approved_submissions,
                        (SELECT COUNT(*) FROM submissions WHERE status = 'rejected') AS rejected_submissions,
                        (SELECT COALESCE(SUM(views), 0)::BIGINT FROM submissions WHERE status = 'approved') AS total_views,
                        (SELECT COALESCE(SUM(payment_amount), 0.0)::FLOAT FROM submissions WHERE status = 'approved') AS total_payments,
                        (SELECT COUNT(*) FROM social_accounts) AS total_social_accounts,
                        (SELECT COUNT(*) FROM social_accounts WHERE status = 'pending') AS pending_social_accounts,
                        (SELECT COALESCE(SUM(payment_amount), 0.0)::FLOAT FROM submissions WHERE status = 'approved' AND COALESCE(payment_status, 'pending') = 'pending') AS pending_payments,
                        (SELECT COALESCE(SUM(payment_amount), 0.0)::FLOAT FROM submissions WHERE status = 'approved' AND payment_status = 'paid') AS completed_payments,
                        (SELECT COUNT(*) FROM submissions WHERE status = 'approved' AND COALESCE(payment_status, 'pending') = 'pending' AND payment_amount > 0) AS pending_payment_submissions,
                        (SELECT COUNT(*) FROM users WHERE current_username IS NOT NULL AND LOWER(LTRIM(current_username, '@')) != LOWER(LTRIM(COALESCE(telegram_username, ''), '@'))) AS changed_username_users
                """)
                return dict(row) if row else {}
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("""
                    SELECT
                        (SELECT COUNT(*) FROM users) AS total_users,
                        (SELECT COUNT(*) FROM submissions) AS total_submissions,
                        (SELECT COUNT(*) FROM submissions WHERE status = 'pending') AS pending_submissions,
                        (SELECT COUNT(*) FROM submissions WHERE status = 'under_review') AS under_review_submissions,
                        (SELECT COUNT(*) FROM submissions WHERE status = 'approved') AS approved_submissions,
                        (SELECT COUNT(*) FROM submissions WHERE status = 'rejected') AS rejected_submissions,
                        (SELECT COALESCE(SUM(views), 0) FROM submissions WHERE status = 'approved') AS total_views,
                        (SELECT COALESCE(SUM(payment_amount), 0.0) FROM submissions WHERE status = 'approved') AS total_payments,
                        (SELECT COUNT(*) FROM social_accounts) AS total_social_accounts,
                        (SELECT COUNT(*) FROM social_accounts WHERE status = 'pending') AS pending_social_accounts,
                        (SELECT COALESCE(SUM(payment_amount), 0.0) FROM submissions WHERE status = 'approved' AND COALESCE(payment_status, 'pending') = 'pending') AS pending_payments,
                        (SELECT COALESCE(SUM(payment_amount), 0.0) FROM submissions WHERE status = 'approved' AND payment_status = 'paid') AS completed_payments,
                        (SELECT COUNT(*) FROM submissions WHERE status = 'approved' AND COALESCE(payment_status, 'pending') = 'pending' AND payment_amount > 0) AS pending_payment_submissions,
                        (SELECT COUNT(*) FROM users WHERE current_username IS NOT NULL AND LOWER(LTRIM(current_username, '@')) != LOWER(LTRIM(COALESCE(telegram_username, ''), '@'))) AS changed_username_users
                """) as cur:
                    row = await cur.fetchone()
                    if row:
                        return {
                            "total_users": row[0],
                            "total_submissions": row[1],
                            "pending_submissions": row[2],
                            "under_review_submissions": row[3],
                            "approved_submissions": row[4],
                            "rejected_submissions": row[5],
                            "total_views": row[6],
                            "total_payments": row[7],
                            "total_social_accounts": row[8],
                            "pending_social_accounts": row[9],
                            "pending_payments": row[10],
                            "completed_payments": row[11],
                            "pending_payment_submissions": row[12],
                            "changed_username_users": row[13],
                        }
                    return {}

    # --- USERS CRUD ---
    async def get_users(self) -> list[dict]:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                user_rows = await conn.fetch("""
                    SELECT 
                        u.id,
                        u.chat_id,
                        u.telegram_username,
                        u.current_username,
                        u.username_changed_at,
                        u.payment_details,
                        u.created_at,
                        COALESCE(SUM(s.views), 0)::INTEGER AS views,
                        COALESCE(SUM(s.payment_amount), 0.0)::FLOAT AS money,
                        COALESCE(SUM(CASE WHEN COALESCE(s.payment_status, 'pending') = 'pending' THEN s.payment_amount ELSE 0 END), 0.0)::FLOAT AS pending_payout,
                        COALESCE(SUM(CASE WHEN s.payment_status = 'paid' THEN s.payment_amount ELSE 0 END), 0.0)::FLOAT AS paid_payout,
                        (SELECT COUNT(*) FROM submissions sub WHERE sub.user_id = u.id) AS submission_count,
                        (SELECT COUNT(*) FROM submissions sub WHERE sub.user_id = u.id AND sub.status = 'approved' AND COALESCE(sub.payment_status, 'pending') = 'pending' AND sub.payment_amount > 0) AS unpaid_submission_count
                    FROM users u
                    LEFT JOIN submissions s ON s.user_id = u.id AND s.status = 'approved'
                    GROUP BY u.id, u.chat_id, u.telegram_username, u.current_username, u.username_changed_at, u.payment_details, u.created_at
                    ORDER BY u.id DESC
                """)
                social_rows = await conn.fetch("""
                    SELECT 
                        sa.id, 
                        sa.user_id, 
                        sa.platform, 
                        sa.handle, 
                        sa.password_encrypted, 
                        COALESCE(sa.status, 'approved') AS status,
                        sa.created_at,
                        COALESCE(SUM(sub.views), 0)::INTEGER AS views,
                        COALESCE(SUM(sub.payment_amount), 0.0)::FLOAT AS money
                    FROM social_accounts sa
                    LEFT JOIN submissions sub ON sub.social_account_id = sa.id AND sub.status = 'approved'
                    GROUP BY sa.id, sa.user_id, sa.platform, sa.handle, sa.password_encrypted, sa.status, sa.created_at
                    ORDER BY sa.id ASC
                """)
                user_list = [dict(r) for r in user_rows]
                social_list = [dict(r) for r in social_rows]
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("""
                    SELECT 
                        u.id,
                        u.chat_id,
                        u.telegram_username,
                        u.current_username,
                        u.username_changed_at,
                        u.payment_details,
                        u.created_at,
                        COALESCE(SUM(s.views), 0) AS views,
                        COALESCE(SUM(s.payment_amount), 0.0) AS money,
                        COALESCE(SUM(CASE WHEN COALESCE(s.payment_status, 'pending') = 'pending' THEN s.payment_amount ELSE 0 END), 0.0) AS pending_payout,
                        COALESCE(SUM(CASE WHEN s.payment_status = 'paid' THEN s.payment_amount ELSE 0 END), 0.0) AS paid_payout,
                        (SELECT COUNT(*) FROM submissions sub WHERE sub.user_id = u.id) AS submission_count,
                        (SELECT COUNT(*) FROM submissions sub WHERE sub.user_id = u.id AND sub.status = 'approved' AND COALESCE(sub.payment_status, 'pending') = 'pending' AND sub.payment_amount > 0) AS unpaid_submission_count
                    FROM users u
                    LEFT JOIN submissions s ON s.user_id = u.id AND s.status = 'approved'
                    GROUP BY u.id, u.chat_id, u.telegram_username, u.current_username, u.username_changed_at, u.payment_details, u.created_at
                    ORDER BY u.id DESC
                """) as cur:
                    u_tuples = await cur.fetchall()
                    user_list = [
                        {
                            "id": r[0], "chat_id": r[1], "telegram_username": r[2],
                            "current_username": r[3], "username_changed_at": r[4],
                            "payment_details": r[5], "created_at": r[6], "views": r[7],
                            "money": r[8], "pending_payout": float(r[9] or 0.0),
                            "paid_payout": float(r[10] or 0.0), "submission_count": r[11],
                            "unpaid_submission_count": r[12]
                        }
                        for r in u_tuples
                    ]
                async with db.execute("""
                    SELECT 
                        sa.id, 
                        sa.user_id, 
                        sa.platform, 
                        sa.handle, 
                        sa.password_encrypted, 
                        COALESCE(sa.status, 'approved') AS status,
                        sa.created_at,
                        COALESCE(SUM(sub.views), 0) AS views,
                        COALESCE(SUM(sub.payment_amount), 0.0) AS money
                    FROM social_accounts sa
                    LEFT JOIN submissions sub ON sub.social_account_id = sa.id AND sub.status = 'approved'
                    GROUP BY sa.id, sa.user_id, sa.platform, sa.handle, sa.password_encrypted, sa.status, sa.created_at
                    ORDER BY sa.id ASC
                """) as cur:
                    s_tuples = await cur.fetchall()
                    social_list = [
                        {"id": r[0], "user_id": r[1], "platform": r[2], "handle": r[3], "password_encrypted": r[4], "status": r[5], "created_at": r[6], "views": r[7], "money": r[8]}
                        for r in s_tuples
                    ]

        socials_by_user = {}
        for s in social_list:
            uid = s["user_id"]
            if uid not in socials_by_user:
                socials_by_user[uid] = []
            decrypted_pass = decrypt_password(s.get("password_encrypted"))
            socials_by_user[uid].append({
                "id": s["id"],
                "platform": s["platform"],
                "handle": s["handle"],
                "status": s.get("status", "approved"),
                "password": decrypted_pass,
                "password_encrypted": s.get("password_encrypted"),
                "created_at": s.get("created_at"),
                "views": s.get("views", 0),
                "money": float(s.get("money", 0.0)),
            })

        res = []
        for u in user_list:
            u["social_accounts"] = socials_by_user.get(u["id"], [])
            reg_u = (u.get("telegram_username") or "").strip().lstrip("@")
            curr_u = (u.get("current_username") or "").strip().lstrip("@")
            # If current_username is tracked and differs from registered handle (case-insensitive)
            u["is_username_changed"] = bool(
                curr_u and reg_u and (curr_u.lower() != reg_u.lower())
            )
            res.append(u)
        return res

    async def update_user_current_username(self, chat_id: int, current_username: str | None) -> bool:
        norm_current = (current_username or "").strip()
        if not norm_current:
            norm_current = "@no_username"
        elif not norm_current.startswith("@") and norm_current != "@no_username":
            norm_current = f"@{norm_current}"

        if self.is_postgres:
            async with self.pool.acquire() as conn:
                await conn.execute("""
                    UPDATE users
                    SET current_username = CASE
                            WHEN LOWER(LTRIM($2, '@')) != LOWER(LTRIM(COALESCE(telegram_username, ''), '@'))
                            THEN $2
                            ELSE NULL
                        END,
                        username_changed_at = CASE 
                            WHEN LOWER(LTRIM($2, '@')) != LOWER(LTRIM(COALESCE(telegram_username, ''), '@'))
                            THEN COALESCE(username_changed_at, NOW())
                            ELSE NULL 
                        END
                    WHERE chat_id = $1
                """, chat_id, norm_current)
                return True
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute("""
                    UPDATE users
                    SET current_username = CASE
                            WHEN LOWER(LTRIM(?, '@')) != LOWER(LTRIM(COALESCE(telegram_username, ''), '@'))
                            THEN ?
                            ELSE NULL
                        END,
                        username_changed_at = CASE 
                            WHEN LOWER(LTRIM(?, '@')) != LOWER(LTRIM(COALESCE(telegram_username, ''), '@'))
                            THEN COALESCE(username_changed_at, CURRENT_TIMESTAMP)
                            ELSE NULL 
                        END
                    WHERE chat_id = ?
                """, (norm_current, norm_current, norm_current, chat_id))
                await db.commit()
                return True

    async def update_user(self, chat_id: int, telegram_username: str | None = None, payment_details: str | None = None) -> bool:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                await conn.execute("""
                    UPDATE users
                    SET 
                        telegram_username = COALESCE($1, telegram_username),
                        payment_details = COALESCE($2, payment_details)
                    WHERE chat_id = $3
                """, telegram_username, payment_details, chat_id)
                return True
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                updates = []
                params = []
                if telegram_username is not None:
                    updates.append("telegram_username = ?")
                    params.append(telegram_username)
                if payment_details is not None:
                    updates.append("payment_details = ?")
                    params.append(payment_details)
                if updates:
                    params.append(chat_id)
                    await db.execute(f"UPDATE users SET {', '.join(updates)} WHERE chat_id = ?", params)
                    await db.commit()
                return True

    async def delete_user(self, chat_id: int) -> bool:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                await conn.execute("DELETE FROM users WHERE chat_id = $1", chat_id)
                return True
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute("DELETE FROM users WHERE chat_id = ?", (chat_id,))
                await db.commit()
                return True

    # --- SOCIAL ACCOUNTS CRUD ---
    async def add_social_account(self, chat_id: int, platform: str, handle: str, password: str) -> int | None:
        norm_platform = platform.strip().lower()
        encrypted_pass = encrypt_password(password)

        if self.is_postgres:
            async with self.pool.acquire() as conn:
                user = await conn.fetchrow("SELECT id FROM users WHERE chat_id = $1", chat_id)
                if not user:
                    return None
                user_id = user["id"]
                # Enforce limit of 1 per platform
                await conn.execute("DELETE FROM social_accounts WHERE user_id = $1 AND platform = $2", user_id, norm_platform)
                row = await conn.fetchrow("""
                    INSERT INTO social_accounts (user_id, platform, handle, password_encrypted)
                    VALUES ($1, $2, $3, $4)
                    RETURNING id
                """, user_id, norm_platform, handle, encrypted_pass)
                return row["id"]
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("SELECT id FROM users WHERE chat_id = ?", (chat_id,)) as cur:
                    user = await cur.fetchone()
                if not user:
                    return None
                user_id = user[0]
                await db.execute("DELETE FROM social_accounts WHERE user_id = ? AND platform = ?", (user_id, norm_platform))
                cur = await db.execute("""
                    INSERT INTO social_accounts (user_id, platform, handle, password_encrypted)
                    VALUES (?, ?, ?, ?)
                """, (user_id, norm_platform, handle, encrypted_pass))
                await db.commit()
                return cur.lastrowid

    async def update_social_account(
        self,
        account_id: int,
        platform: str | None = None,
        handle: str | None = None,
        password: str | None = None,
        status: str | None = None,
    ) -> bool:
        encrypted_pass = encrypt_password(password) if password is not None else None
        norm_platform = platform.strip().lower() if platform is not None else None
        norm_status = status.strip().lower() if status is not None else None

        if self.is_postgres:
            async with self.pool.acquire() as conn:
                await conn.execute("""
                    UPDATE social_accounts
                    SET 
                        platform = COALESCE($1, platform),
                        handle = COALESCE($2, handle),
                        password_encrypted = COALESCE($3, password_encrypted),
                        status = COALESCE($4, status)
                    WHERE id = $5
                """, norm_platform, handle, encrypted_pass, norm_status, account_id)
                return True
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                updates = []
                params = []
                if norm_platform is not None:
                    updates.append("platform = ?")
                    params.append(norm_platform)
                if handle is not None:
                    updates.append("handle = ?")
                    params.append(handle)
                if encrypted_pass is not None:
                    updates.append("password_encrypted = ?")
                    params.append(encrypted_pass)
                if norm_status is not None:
                    updates.append("status = ?")
                    params.append(norm_status)
                if updates:
                    params.append(account_id)
                    await db.execute(f"UPDATE social_accounts SET {', '.join(updates)} WHERE id = ?", params)
                    await db.commit()
                return True

    async def get_social_account_with_user(self, account_id: int) -> dict | None:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow("""
                    SELECT 
                        sa.id,
                        sa.user_id,
                        sa.platform,
                        sa.handle,
                        sa.password_encrypted,
                        COALESCE(sa.status, 'approved') AS status,
                        sa.created_at,
                        u.chat_id,
                        u.telegram_username
                    FROM social_accounts sa
                    JOIN users u ON u.id = sa.user_id
                    WHERE sa.id = $1
                """, account_id)
                return dict(row) if row else None
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("""
                    SELECT 
                        sa.id,
                        sa.user_id,
                        sa.platform,
                        sa.handle,
                        sa.password_encrypted,
                        COALESCE(sa.status, 'approved') AS status,
                        sa.created_at,
                        u.chat_id,
                        u.telegram_username
                    FROM social_accounts sa
                    JOIN users u ON u.id = sa.user_id
                    WHERE sa.id = ?
                """, (account_id,)) as cur:
                    r = await cur.fetchone()
                    if r:
                        return {
                            "id": r[0],
                            "user_id": r[1],
                            "platform": r[2],
                            "handle": r[3],
                            "password_encrypted": r[4],
                            "status": r[5],
                            "created_at": r[6],
                            "chat_id": r[7],
                            "telegram_username": r[8],
                        }
                    return None

    async def review_social_account(self, account_id: int, status: str) -> dict | None:
        norm_status = status.strip().lower()
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                await conn.execute("UPDATE social_accounts SET status = $1 WHERE id = $2", norm_status, account_id)
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute("UPDATE social_accounts SET status = ? WHERE id = ?", (norm_status, account_id))
                await db.commit()
        return await self.get_social_account_with_user(account_id)

    async def delete_social_account(self, account_id: int) -> bool:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                await conn.execute("DELETE FROM social_accounts WHERE id = $1", account_id)
                return True
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute("DELETE FROM social_accounts WHERE id = ?", (account_id,))
                await db.commit()
                return True

    # --- SUBMISSIONS CRUD ---
    async def get_submissions(self) -> list[dict]:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT 
                        s.id,
                        s.user_id,
                        u.chat_id,
                        u.telegram_username,
                        u.current_username,
                        u.username_changed_at,
                        u.payment_details,
                        s.social_account_id,
                        sa.platform,
                        sa.handle,
                        s.link,
                        s.caption,
                        s.views,
                        COALESCE(s.payment_amount, 0.0)::FLOAT AS payment_amount,
                        s.status,
                        COALESCE(s.payment_status, 'pending') AS payment_status,
                        s.paid_at,
                        s.submitted_at
                    FROM submissions s
                    JOIN users u ON s.user_id = u.id
                    JOIN social_accounts sa ON s.social_account_id = sa.id
                    ORDER BY s.id DESC
                """)
                res = []
                for r in rows:
                    item = dict(r)
                    reg_u = (item.get("telegram_username") or "").strip().lstrip("@")
                    curr_u = (item.get("current_username") or "").strip().lstrip("@")
                    item["is_username_changed"] = bool(curr_u and reg_u and (curr_u.lower() != reg_u.lower()))
                    res.append(item)
                return res
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("""
                    SELECT 
                        s.id,
                        s.user_id,
                        u.chat_id,
                        u.telegram_username,
                        u.current_username,
                        u.username_changed_at,
                        u.payment_details,
                        s.social_account_id,
                        sa.platform,
                        sa.handle,
                        s.link,
                        s.caption,
                        s.views,
                        COALESCE(s.payment_amount, 0.0) AS payment_amount,
                        s.status,
                        COALESCE(s.payment_status, 'pending') AS payment_status,
                        s.paid_at,
                        s.submitted_at
                    FROM submissions s
                    JOIN users u ON s.user_id = u.id
                    JOIN social_accounts sa ON s.social_account_id = sa.id
                    ORDER BY s.id DESC
                """) as cur:
                    rows = await cur.fetchall()
                    res = []
                    for r in rows:
                        reg_u = (r[3] or "").strip().lstrip("@")
                        curr_u = (r[4] or "").strip().lstrip("@")
                        is_changed = bool(curr_u and reg_u and (curr_u.lower() != reg_u.lower()))
                        res.append({
                            "id": r[0], "user_id": r[1], "chat_id": r[2],
                            "telegram_username": r[3], "current_username": r[4],
                            "username_changed_at": r[5], "payment_details": r[6],
                            "social_account_id": r[7], "platform": r[8], "handle": r[9],
                            "link": r[10], "caption": r[11], "views": r[12],
                            "payment_amount": r[13], "status": r[14],
                            "payment_status": r[15], "paid_at": r[16], "submitted_at": r[17],
                            "is_username_changed": is_changed,
                        })
                    return res

    async def update_submission(
        self,
        submission_id: int,
        views: int | None = None,
        payment_amount: float | None = None,
        status: str | None = None,
        link: str | None = None,
        caption: str | None = None,
        payment_status: str | None = None,
    ) -> dict | None:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow("""
                    UPDATE submissions
                    SET 
                        views = COALESCE($1, views),
                        payment_amount = COALESCE($2, payment_amount),
                        status = COALESCE($3, status),
                        link = COALESCE($4, link),
                        caption = COALESCE($5, caption),
                        payment_status = COALESCE($6, payment_status),
                        paid_at = CASE 
                            WHEN $6 = 'paid' THEN NOW() 
                            WHEN $6 = 'pending' THEN NULL 
                            ELSE paid_at 
                        END
                    WHERE id = $7
                    RETURNING 
                        id, user_id, link, caption, views, payment_amount, status, payment_status, paid_at, submitted_at,
                        (SELECT chat_id FROM users WHERE id = submissions.user_id) AS chat_id,
                        (SELECT telegram_username FROM users WHERE id = submissions.user_id) AS telegram_username,
                        (SELECT payment_details FROM users WHERE id = submissions.user_id) AS payment_details
                """, views, payment_amount, status, link, caption, payment_status, submission_id)
                return dict(row) if row else None
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                updates = []
                params = []
                if views is not None:
                    updates.append("views = ?")
                    params.append(views)
                if payment_amount is not None:
                    updates.append("payment_amount = ?")
                    params.append(payment_amount)
                if status is not None:
                    updates.append("status = ?")
                    params.append(status)
                if link is not None:
                    updates.append("link = ?")
                    params.append(link)
                if caption is not None:
                    updates.append("caption = ?")
                    params.append(caption)
                if payment_status is not None:
                    updates.append("payment_status = ?")
                    params.append(payment_status)
                    if payment_status == 'paid':
                        updates.append("paid_at = CURRENT_TIMESTAMP")
                    elif payment_status == 'pending':
                        updates.append("paid_at = NULL")
                if updates:
                    params.append(submission_id)
                    await db.execute(f"UPDATE submissions SET {', '.join(updates)} WHERE id = ?", params)
                    await db.commit()

                async with db.execute("""
                    SELECT s.id, s.user_id, s.link, s.caption, s.views, s.payment_amount, s.status, s.payment_status, s.paid_at, s.submitted_at,
                           u.chat_id, u.telegram_username, u.payment_details
                    FROM submissions s
                    JOIN users u ON s.user_id = u.id
                    WHERE s.id = ?
                """, (submission_id,)) as cur:
                    row = await cur.fetchone()
                    if not row:
                        return None
                    return {
                        "id": row[0], "user_id": row[1], "link": row[2], "caption": row[3],
                        "views": row[4], "payment_amount": row[5], "status": row[6],
                        "payment_status": row[7], "paid_at": row[8], "submitted_at": row[9],
                        "chat_id": row[10], "telegram_username": row[11], "payment_details": row[12]
                    }

    async def create_submission_by_admin(
        self,
        chat_id: int,
        link: str,
        platform: str,
        caption: str | None = None,
        views: int = 0,
        payment_amount: float = 0.0,
        status: str = "approved",
        payment_status: str = "pending",
    ) -> dict | None:
        norm_plat = platform.strip().lower()
        if norm_plat not in ("youtube", "tiktok", "instagram", "facebook", "twitter"):
            norm_plat = "tiktok"
        norm_status = status.strip().lower()
        if norm_status not in ("pending", "under_review", "approved", "rejected"):
            norm_status = "approved"
        norm_pay_status = payment_status.strip().lower()
        if norm_pay_status not in ("pending", "paid"):
            norm_pay_status = "pending"

        if self.is_postgres:
            async with self.pool.acquire() as conn:
                user = await conn.fetchrow("SELECT id, telegram_username FROM users WHERE chat_id = $1", chat_id)
                if not user:
                    return None
                user_id = user["id"]
                sa = await conn.fetchrow(
                    "SELECT id FROM social_accounts WHERE user_id = $1 AND platform = $2",
                    user_id,
                    norm_plat,
                )
                if sa:
                    sa_id = sa["id"]
                else:
                    base_handle = (user["telegram_username"] or f"user_{chat_id}").strip()
                    if not base_handle.startswith("@"):
                        base_handle = f"@{base_handle}"
                    try:
                        sa_row = await conn.fetchrow(
                            """
                            INSERT INTO social_accounts (user_id, platform, handle, password_encrypted, status)
                            VALUES ($1, $2, $3, '', 'approved')
                            RETURNING id
                            """,
                            user_id,
                            norm_plat,
                            base_handle,
                        )
                    except Exception:
                        sa_row = await conn.fetchrow(
                            """
                            INSERT INTO social_accounts (user_id, platform, handle, password_encrypted, status)
                            VALUES ($1, $2, $3, '', 'approved')
                            RETURNING id
                            """,
                            user_id,
                            norm_plat,
                            f"{base_handle}_{chat_id}",
                        )
                    sa_id = sa_row["id"]

                row = await conn.fetchrow(
                    """
                    INSERT INTO submissions (user_id, social_account_id, link, caption, views, payment_amount, status, payment_status)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                    RETURNING id
                    """,
                    user_id,
                    sa_id,
                    link.strip(),
                    (caption or "").strip() or None,
                    int(views),
                    float(payment_amount),
                    norm_status,
                    norm_pay_status,
                )
                return await self.get_submission_by_id(row["id"])
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("SELECT id, telegram_username FROM users WHERE chat_id = ?", (chat_id,)) as cur:
                    u_row = await cur.fetchone()
                if not u_row:
                    return None
                user_id, tg_uname = u_row[0], u_row[1]
                async with db.execute(
                    "SELECT id FROM social_accounts WHERE user_id = ? AND platform = ?",
                    (user_id, norm_plat),
                ) as cur:
                    sa_row = await cur.fetchone()
                if sa_row:
                    sa_id = sa_row[0]
                else:
                    base_handle = (tg_uname or f"user_{chat_id}").strip()
                    if not base_handle.startswith("@"):
                        base_handle = f"@{base_handle}"
                    try:
                        cur = await db.execute(
                            """
                            INSERT INTO social_accounts (user_id, platform, handle, password_encrypted, status)
                            VALUES (?, ?, ?, '', 'approved')
                            """,
                            (user_id, norm_plat, base_handle),
                        )
                    except Exception:
                        cur = await db.execute(
                            """
                            INSERT INTO social_accounts (user_id, platform, handle, password_encrypted, status)
                            VALUES (?, ?, ?, '', 'approved')
                            """,
                            (user_id, norm_plat, f"{base_handle}_{chat_id}"),
                        )
                    sa_id = cur.lastrowid

                cur = await db.execute(
                    """
                    INSERT INTO submissions (user_id, social_account_id, link, caption, views, payment_amount, status, payment_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        sa_id,
                        link.strip(),
                        (caption or "").strip() or None,
                        int(views),
                        float(payment_amount),
                        norm_status,
                        norm_pay_status,
                    ),
                )
                sub_id = cur.lastrowid
                await db.commit()
            return await self.get_submission_by_id(sub_id)

    async def get_submission_by_id(self, submission_id: int) -> dict | None:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow("""
                    SELECT 
                        s.id, s.user_id, u.chat_id, u.telegram_username,
                        sa.platform, sa.handle, s.link, s.caption,
                        s.views, COALESCE(s.payment_amount, 0.0)::FLOAT AS payment_amount,
                        s.status, COALESCE(s.payment_status, 'pending') AS payment_status
                    FROM submissions s
                    JOIN users u ON s.user_id = u.id
                    JOIN social_accounts sa ON s.social_account_id = sa.id
                    WHERE s.id = $1
                """, submission_id)
                return dict(row) if row else None
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("""
                    SELECT 
                        s.id, s.user_id, u.chat_id, u.telegram_username,
                        sa.platform, sa.handle, s.link, s.caption,
                        s.views, COALESCE(s.payment_amount, 0.0),
                        s.status, COALESCE(s.payment_status, 'pending')
                    FROM submissions s
                    JOIN users u ON s.user_id = u.id
                    JOIN social_accounts sa ON s.social_account_id = sa.id
                    WHERE s.id = ?
                """, (submission_id,)) as cur:
                    r = await cur.fetchone()
                    if not r:
                        return None
                    return {
                        "id": r[0], "user_id": r[1], "chat_id": r[2], "telegram_username": r[3],
                        "platform": r[4], "handle": r[5], "link": r[6], "caption": r[7],
                        "views": r[8], "payment_amount": float(r[9] or 0.0),
                        "status": r[10], "payment_status": r[11],
                    }

    async def get_unpaid_submissions_for_sync(self) -> list[dict]:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT 
                        s.id, sa.platform, s.link, s.views,
                        COALESCE(s.payment_amount, 0.0)::FLOAT AS payment_amount,
                        s.status, COALESCE(s.payment_status, 'pending') AS payment_status
                    FROM submissions s
                    JOIN social_accounts sa ON s.social_account_id = sa.id
                    WHERE s.status = 'approved' AND COALESCE(s.payment_status, 'pending') != 'paid'
                    ORDER BY s.id DESC
                """)
                return [dict(r) for r in rows]
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("""
                    SELECT 
                        s.id, sa.platform, s.link, s.views,
                        COALESCE(s.payment_amount, 0.0),
                        s.status, COALESCE(s.payment_status, 'pending')
                    FROM submissions s
                    JOIN social_accounts sa ON s.social_account_id = sa.id
                    WHERE s.status = 'approved' AND COALESCE(s.payment_status, 'pending') != 'paid'
                    ORDER BY s.id DESC
                """) as cur:
                    rows = await cur.fetchall()
                    return [
                        {
                            "id": r[0], "platform": r[1], "link": r[2], "views": r[3],
                            "payment_amount": float(r[4] or 0.0), "status": r[5], "payment_status": r[6],
                        }
                        for r in rows
                    ]

    async def get_submission_user_payment_details(self, submission_id: int) -> tuple[bool, str]:
        """Returns (submission_exists, payment_details_str)."""
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow("""
                    SELECT u.payment_details
                    FROM submissions s
                    JOIN users u ON s.user_id = u.id
                    WHERE s.id = $1
                """, submission_id)
                if not row:
                    return False, ""
                return True, (row["payment_details"] or "").strip()
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("""
                    SELECT u.payment_details
                    FROM submissions s
                    JOIN users u ON s.user_id = u.id
                    WHERE s.id = ?
                """, (submission_id,)) as cur:
                    row = await cur.fetchone()
                    if not row:
                        return False, ""
                    return True, (row[0] or "").strip()

    async def get_user_payment_details_str(self, chat_id: int) -> tuple[bool, str]:
        """Returns (user_exists, payment_details_str)."""
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow("SELECT payment_details FROM users WHERE chat_id = $1", chat_id)
                if not row:
                    return False, ""
                return True, (row["payment_details"] or "").strip()
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("SELECT payment_details FROM users WHERE chat_id = ?", (chat_id,)) as cur:
                    row = await cur.fetchone()
                    if not row:
                        return False, ""
                    return True, (row[0] or "").strip()

    async def mark_submission_paid(self, submission_id: int) -> dict | None:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow("""
                    UPDATE submissions
                    SET payment_status = 'paid', paid_at = NOW()
                    WHERE id = $1
                    RETURNING 
                        id, user_id, link, caption, views, payment_amount, status, payment_status, paid_at, submitted_at,
                        (SELECT chat_id FROM users WHERE id = submissions.user_id) AS chat_id,
                        (SELECT telegram_username FROM users WHERE id = submissions.user_id) AS telegram_username,
                        (SELECT payment_details FROM users WHERE id = submissions.user_id) AS payment_details
                """, submission_id)
                return dict(row) if row else None
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute("""
                    UPDATE submissions 
                    SET payment_status = 'paid', paid_at = CURRENT_TIMESTAMP 
                    WHERE id = ?
                """, (submission_id,))
                await db.commit()
                async with db.execute("""
                    SELECT s.id, s.user_id, s.link, s.caption, s.views, s.payment_amount, s.status, s.payment_status, s.paid_at, s.submitted_at,
                           u.chat_id, u.telegram_username, u.payment_details
                    FROM submissions s
                    JOIN users u ON s.user_id = u.id
                    WHERE s.id = ?
                """, (submission_id,)) as cur:
                    r = await cur.fetchone()
                    if not r:
                        return None
                    return {
                        "id": r[0], "user_id": r[1], "link": r[2], "caption": r[3],
                        "views": r[4], "payment_amount": r[5], "status": r[6],
                        "payment_status": r[7], "paid_at": r[8], "submitted_at": r[9],
                        "chat_id": r[10], "telegram_username": r[11], "payment_details": r[12]
                    }

    async def mark_user_submissions_paid(self, chat_id: int) -> dict:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                user = await conn.fetchrow("SELECT id, chat_id, telegram_username, payment_details FROM users WHERE chat_id = $1", chat_id)
                if not user:
                    return {"affected": 0, "total_paid": 0.0, "user": None}
                user_id = user["id"]
                sum_row = await conn.fetchrow("""
                    SELECT 
                        COUNT(*)::INTEGER AS count,
                        COALESCE(SUM(payment_amount), 0.0)::FLOAT AS total
                    FROM submissions
                    WHERE user_id = $1 AND status = 'approved' AND COALESCE(payment_status, 'pending') = 'pending'
                """, user_id)
                await conn.execute("""
                    UPDATE submissions 
                    SET payment_status = 'paid', paid_at = NOW() 
                    WHERE user_id = $1 AND status = 'approved' AND COALESCE(payment_status, 'pending') = 'pending'
                """, user_id)
                return {
                    "affected": sum_row["count"] if sum_row else 0,
                    "total_paid": float(sum_row["total"] if sum_row else 0.0),
                    "user": dict(user),
                }
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("SELECT id, chat_id, telegram_username, payment_details FROM users WHERE chat_id = ?", (chat_id,)) as cur:
                    u_row = await cur.fetchone()
                if not u_row:
                    return {"affected": 0, "total_paid": 0.0, "user": None}
                user_id = u_row[0]
                user_dict = {"id": u_row[0], "chat_id": u_row[1], "telegram_username": u_row[2], "payment_details": u_row[3]}
                async with db.execute("""
                    SELECT COUNT(*), COALESCE(SUM(payment_amount), 0.0)
                    FROM submissions
                    WHERE user_id = ? AND status = 'approved' AND COALESCE(payment_status, 'pending') = 'pending'
                """, (user_id,)) as cur:
                    s_row = await cur.fetchone()
                count = s_row[0] if s_row else 0
                total = float(s_row[1]) if s_row else 0.0
                await db.execute("""
                    UPDATE submissions 
                    SET payment_status = 'paid', paid_at = CURRENT_TIMESTAMP 
                    WHERE user_id = ? AND status = 'approved' AND COALESCE(payment_status, 'pending') = 'pending'
                """, (user_id,))
                await db.commit()
                return {
                    "affected": count,
                    "total_paid": total,
                    "user": user_dict,
                }

    async def delete_submission(self, submission_id: int) -> bool:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                await conn.execute("DELETE FROM submissions WHERE id = $1", submission_id)
                return True
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute("DELETE FROM submissions WHERE id = ?", (submission_id,))
                await db.commit()
                return True

    async def get_all_chat_ids(self) -> list[int]:
        """Returns distinct Telegram chat IDs for all registered clippers."""
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch("SELECT DISTINCT chat_id FROM users WHERE chat_id IS NOT NULL")
                return [r["chat_id"] for r in rows]
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("SELECT DISTINCT chat_id FROM users WHERE chat_id IS NOT NULL") as cur:
                    rows = await cur.fetchall()
                    return [r[0] for r in rows]

    async def reset_clippers_stats(self, chat_id: int | None = None) -> dict:
        """
        Resets views and payment_amount to 0 on submissions.
        If chat_id is provided, only resets for that user.
        If chat_id is None, resets for ALL clippers.
        """
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                if chat_id is not None:
                    user = await conn.fetchrow("SELECT id FROM users WHERE chat_id = $1", chat_id)
                    if not user:
                        return {"affected_submissions": 0, "total_views_reset": 0, "total_payments_reset": 0.0}
                    user_id = user["id"]
                    before = await conn.fetchrow("""
                        SELECT 
                            COUNT(*)::INTEGER AS affected,
                            COALESCE(SUM(views), 0)::BIGINT AS views_reset,
                            COALESCE(SUM(payment_amount), 0.0)::FLOAT AS pay_reset
                        FROM submissions
                        WHERE user_id = $1 AND (views > 0 OR payment_amount > 0)
                    """, user_id)
                    await conn.execute("UPDATE submissions SET views = 0, payment_amount = 0.0 WHERE user_id = $1", user_id)
                else:
                    before = await conn.fetchrow("""
                        SELECT 
                            COUNT(*)::INTEGER AS affected,
                            COALESCE(SUM(views), 0)::BIGINT AS views_reset,
                            COALESCE(SUM(payment_amount), 0.0)::FLOAT AS pay_reset
                        FROM submissions
                        WHERE views > 0 OR payment_amount > 0
                    """)
                    await conn.execute("UPDATE submissions SET views = 0, payment_amount = 0.0")

                return {
                    "affected_submissions": before["affected"] if before else 0,
                    "total_views_reset": before["views_reset"] if before else 0,
                    "total_payments_reset": float(before["pay_reset"] if before else 0.0),
                }
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                if chat_id is not None:
                    async with db.execute("SELECT id FROM users WHERE chat_id = ?", (chat_id,)) as cur:
                        user = await cur.fetchone()
                    if not user:
                        return {"affected_submissions": 0, "total_views_reset": 0, "total_payments_reset": 0.0}
                    user_id = user[0]
                    async with db.execute("""
                        SELECT 
                            COUNT(*),
                            COALESCE(SUM(views), 0),
                            COALESCE(SUM(payment_amount), 0.0)
                        FROM submissions
                        WHERE user_id = ? AND (views > 0 OR payment_amount > 0)
                    """, (user_id,)) as cur:
                        row = await cur.fetchone()
                    affected = row[0] if row else 0
                    views_reset = row[1] if row else 0
                    pay_reset = float(row[2]) if row else 0.0
                    await db.execute("UPDATE submissions SET views = 0, payment_amount = 0.0 WHERE user_id = ?", (user_id,))
                else:
                    async with db.execute("""
                        SELECT 
                            COUNT(*),
                            COALESCE(SUM(views), 0),
                            COALESCE(SUM(payment_amount), 0.0)
                        FROM submissions
                        WHERE views > 0 OR payment_amount > 0
                    """) as cur:
                        row = await cur.fetchone()
                    affected = row[0] if row else 0
                    views_reset = row[1] if row else 0
                    pay_reset = float(row[2]) if row else 0.0
                    await db.execute("UPDATE submissions SET views = 0, payment_amount = 0.0")
                await db.commit()
                return {
                    "affected_submissions": affected,
                    "total_views_reset": views_reset,
                    "total_payments_reset": pay_reset,
                }

    # --- PLATFORM RATES ---
    async def get_platform_rates(self) -> dict[str, float]:
        defaults = {"youtube": 60.0, "tiktok": 60.0, "twitter": 45.0, "instagram": 40.0, "facebook": 40.0}
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch("SELECT platform, rate_per_1000::FLOAT FROM platform_rates")
                if rows:
                    for r in rows:
                        defaults[r["platform"].lower()] = float(r["rate_per_1000"])
                return defaults
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("SELECT platform, rate_per_1000 FROM platform_rates") as cur:
                    rows = await cur.fetchall()
                    if rows:
                        for r in rows:
                            defaults[r[0].lower()] = float(r[1])
                return defaults

    async def get_platform_rate(self, platform: str | None) -> float:
        rates = await self.get_platform_rates()
        p = (platform or "").lower().strip()
        if "youtube" in p or "youtu" in p:
            return rates.get("youtube", 60.0)
        if "tiktok" in p:
            return rates.get("tiktok", 60.0)
        if "twitter" in p or p == "x":
            return rates.get("twitter", 45.0)
        if "instagram" in p or p == "ig":
            return rates.get("instagram", 40.0)
        if "facebook" in p or p == "fb":
            return rates.get("facebook", 40.0)
        return rates.get(p, 50.0)

    async def update_platform_rates(self, rates: dict[str, float]) -> dict[str, float]:
        current = await self.get_platform_rates()
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                for plat, rate in rates.items():
                    plat_clean = plat.lower().strip()
                    try:
                        rate_val = float(rate)
                    except (ValueError, TypeError):
                        continue
                    await conn.execute("""
                        INSERT INTO platform_rates (platform, rate_per_1000, updated_at)
                        VALUES ($1, $2, NOW())
                        ON CONFLICT (platform)
                        DO UPDATE SET rate_per_1000 = EXCLUDED.rate_per_1000, updated_at = NOW()
                    """, plat_clean, rate_val)
                    current[plat_clean] = rate_val
                return current
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                for plat, rate in rates.items():
                    plat_clean = plat.lower().strip()
                    try:
                        rate_val = float(rate)
                    except (ValueError, TypeError):
                        continue
                    await db.execute("""
                        INSERT INTO platform_rates (platform, rate_per_1000, updated_at)
                        VALUES (?, ?, CURRENT_TIMESTAMP)
                        ON CONFLICT(platform) DO UPDATE SET rate_per_1000 = excluded.rate_per_1000, updated_at = CURRENT_TIMESTAMP
                    """, (plat_clean, rate_val))
                    current[plat_clean] = rate_val
                await db.commit()
                return current

    # --- APP SETTINGS (ADMIN PASSWORD, ETC.) ---
    async def get_app_setting(self, key: str, default: str | None = None) -> str | None:
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                val = await conn.fetchval("SELECT value FROM app_settings WHERE key = $1", key)
                return str(val) if val is not None else default
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("SELECT value FROM app_settings WHERE key = ?", (key,)) as cur:
                    row = await cur.fetchone()
                    return str(row[0]) if row else default

    async def set_app_setting(self, key: str, value: str):
        if self.is_postgres:
            async with self.pool.acquire() as conn:
                await conn.execute("""
                    INSERT INTO app_settings (key, value, updated_at)
                    VALUES ($1, $2, NOW())
                    ON CONFLICT (key) DO UPDATE
                    SET value = EXCLUDED.value, updated_at = NOW()
                """, key, str(value))
        else:
            import aiosqlite
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute("""
                    INSERT OR REPLACE INTO app_settings (key, value, updated_at)
                    VALUES (?, ?, CURRENT_TIMESTAMP)
                """, (key, str(value)))
                await db.commit()

backend_db = BackendDatabase(DATABASE_URL)
