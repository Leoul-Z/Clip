import asyncio
import html
import logging
import os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import FileResponse
from starlette.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.auth import get_admin_token, get_current_admin, set_active_admin_password, verify_admin_password
from backend.config import ADMIN_PORTAL_PASSWORD, BOT_TOKEN, CORS_ORIGINS, PORT
from backend.database import backend_db
from backend.services.views_fetcher import fetch_video_views
from backend.telegram import get_telegram_chat, send_telegram_message

logging.basicConfig(level=logging.INFO)

@asynccontextmanager
async def lifespan(app: FastAPI):
    await backend_db.connect()
    # Initialize / load persisted admin password
    saved_pwd = await backend_db.get_app_setting("admin_password")
    if saved_pwd:
        set_active_admin_password(saved_pwd)
    else:
        await backend_db.set_app_setting("admin_password", ADMIN_PORTAL_PASSWORD)
        set_active_admin_password(ADMIN_PORTAL_PASSWORD)
    yield
    await backend_db.close()

app = FastAPI(
    title="Clipper Admin API",
    description="Standalone Backend API for Ethio Clippers Admin Portal & Dashboard",
    version="2.0.0",
    lifespan=lifespan,
)

# CORS configuration for React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if "*" in CORS_ORIGINS else CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- REQUEST SCHEMAS ---
class LoginRequest(BaseModel):
    password: str

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

class UpdateUserRequest(BaseModel):
    telegram_username: Optional[str] = None
    payment_details: Optional[str] = None

class CreateSocialRequest(BaseModel):
    platform: str
    handle: str
    password: str

class UpdateSocialRequest(BaseModel):
    platform: Optional[str] = None
    handle: Optional[str] = None
    password: Optional[str] = None
    status: Optional[str] = None

class ReviewSocialRequest(BaseModel):
    status: str
    message: Optional[str] = None
    notify_user: bool = True

class CreateSubmissionRequest(BaseModel):
    chat_id: int
    link: str
    caption: Optional[str] = None
    platform: Optional[str] = None
    views: int = 0
    payment_amount: Optional[float] = None
    status: str = "approved"
    payment_status: str = "pending"

class UpdateSubmissionRequest(BaseModel):
    views: Optional[int] = None
    payment_amount: Optional[float] = None
    status: Optional[str] = None
    link: Optional[str] = None
    caption: Optional[str] = None
    payment_status: Optional[str] = None
    notify_user: bool = True

class MarkSubmissionPaidRequest(BaseModel):
    notify_user: bool = True
    custom_message: Optional[str] = None

class SendMessageRequest(BaseModel):
    chat_id: Optional[int] = None
    message: str

class UpdateRatesRequest(BaseModel):
    rates: dict[str, float]

class ResetStatsRequest(BaseModel):
    chat_id: Optional[int] = None
    notify_users: bool = False
    broadcast_message: Optional[str] = None

# --- PUBLIC ROUTES ---
@app.get("/health")
@app.get("/ping")
async def health_check():
    return {"status": "ok", "service": "clipper-admin-backend"}

@app.post("/api/admin/login")
async def admin_login(body: LoginRequest):
    if not verify_admin_password(body.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin master password",
        )
    return {"success": True, "token": get_admin_token()}

@app.post("/api/admin/change-password")
async def admin_change_password(body: ChangePasswordRequest):
    if not verify_admin_password(body.current_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current master password is incorrect",
        )
    new_pwd = body.new_password.strip()
    if len(new_pwd) < 4:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be at least 4 characters long",
        )
    await backend_db.set_app_setting("admin_password", new_pwd)
    set_active_admin_password(new_pwd)
    return {
        "success": True,
        "token": get_admin_token(),
        "message": "Master password changed successfully",
    }

# --- PROTECTED ADMIN ROUTES ---
@app.get("/api/admin/me")
async def admin_verify(_: bool = Depends(get_current_admin)):
    return {"authenticated": True}

@app.get("/api/admin/stats")
async def get_stats(_: bool = Depends(get_current_admin)):
    return await backend_db.get_stats()

# --- USERS CRUD ---
@app.get("/api/admin/users")
async def list_users(_: bool = Depends(get_current_admin)):
    return await backend_db.get_users()

@app.put("/api/admin/users/{chat_id}")
async def update_user(chat_id: int, body: UpdateUserRequest, _: bool = Depends(get_current_admin)):
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Admins cannot edit clipper usernames or bank details. Clippers manage their own credentials via Telegram.",
    )

@app.delete("/api/admin/users/{chat_id}")
async def delete_user(chat_id: int, _: bool = Depends(get_current_admin)):
    success = await backend_db.delete_user(chat_id)
    return {"success": success, "message": "User deleted"}

@app.post("/api/admin/users/sync-usernames")
async def sync_telegram_usernames(_: bool = Depends(get_current_admin)):
    """
    Checks all clippers directly via Telegram Bot API (getChat)
    to detect if any clipper changed their Telegram username or removed it.
    Updates current_username and username_changed_at in the database.
    Does NOT remove or overwrite the original registered username.
    """
    if not BOT_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="BOT_TOKEN is not configured on the backend server.",
        )

    users = await backend_db.get_users()
    sem = asyncio.Semaphore(10)

    async def fetch_user_tg(u):
        chat_id = u["chat_id"]
        async with sem:
            try:
                chat_info = await get_telegram_chat(chat_id)
                await asyncio.sleep(0.02)
                return u, chat_info
            except Exception as e:
                logging.warning(f"Error checking username for {chat_id}: {e}")
                return u, None

    results = []
    if users:
        results = await asyncio.gather(*(fetch_user_tg(u) for u in users))

    checked_count = 0
    changed_count = 0

    for u, chat_info in results:
        if not chat_info:
            continue
        checked_count += 1
        chat_id = u["chat_id"]
        reg_username = (u.get("telegram_username") or "").strip().lstrip("@")
        tg_raw = chat_info.get("username")
        current_uname = f"@{tg_raw}" if tg_raw else "@no_username"
        await backend_db.update_user_current_username(chat_id, current_uname)
        if reg_username and current_uname.lstrip("@").lower() != reg_username.lower():
            changed_count += 1

    return {
        "message": f"Checked {checked_count} clippers on Telegram. {changed_count} clippers have changed their username.",
        "checked": checked_count,
        "changed": changed_count,
    }

@app.post("/api/admin/users/{chat_id}/sync-username")
async def sync_single_user_username(chat_id: int, _: bool = Depends(get_current_admin)):
    chat_info = await get_telegram_chat(chat_id)
    if not chat_info:
        raise HTTPException(status_code=400, detail="Could not retrieve Telegram profile for this chat ID.")
    tg_raw = chat_info.get("username")
    current_uname = f"@{tg_raw}" if tg_raw else "@no_username"
    await backend_db.update_user_current_username(chat_id, current_uname)
    return {
        "chat_id": chat_id,
        "current_username": current_uname,
        "message": f"Updated current Telegram username to {current_uname}"
    }

@app.post("/api/admin/users/{chat_id}/socials")
async def add_social_for_user(chat_id: int, body: CreateSocialRequest, _: bool = Depends(get_current_admin)):
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Clippers must link their own social accounts via the Telegram bot.",
    )

@app.put("/api/admin/socials/{account_id}")
async def update_social(account_id: int, body: UpdateSocialRequest, _: bool = Depends(get_current_admin)):
    # Admin cannot edit account handles or platforms - only password
    success = await backend_db.update_social_account(
        account_id=account_id,
        platform=None,
        handle=None,
        password=body.password,
    )
    return {"success": success, "message": "Social account password updated"}

@app.post("/api/admin/socials/{account_id}/review")
async def review_social(account_id: int, body: ReviewSocialRequest, _: bool = Depends(get_current_admin)):
    st = body.status.strip().lower()
    if st not in ("approved", "rejected", "pending"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Status must be 'approved', 'rejected', or 'pending'",
        )

    res = await backend_db.review_social_account(account_id=account_id, status=st)
    if not res:
        raise HTTPException(status_code=404, detail=f"Social account #{account_id} not found")

    # If notification is enabled, send Telegram DM
    if body.notify_user and res.get("chat_id"):
        plat_name = (res.get("platform") or "Social").title()
        handle_val = res.get("handle") or ""
        custom_note = f"\n📝 <b>Admin Note:</b> <i>{html.escape(body.message.strip())}</i>\n" if body.message and body.message.strip() else ""

        if st == "approved":
            msg_text = (
                f"🎉 <b>Social Account Approved!</b>\n\n"
                f"Your <b>{plat_name}</b> account (<code>{html.escape(handle_val)}</code>) has been approved by the admin.\n"
                f"{custom_note}\n"
                f"🚀 You can now submit your video clips posted from this handle under <b>🔗 Submit Clip</b>!"
            )
        elif st == "rejected":
            msg_text = (
                f"⚠️ <b>Social Account Not Approved</b>\n\n"
                f"Your <b>{plat_name}</b> account (<code>{html.escape(handle_val)}</code>) was not approved by the admin.\n"
                f"{custom_note}\n"
                f"Please verify your handle/password and link your account again under <b>📱 Link Social Account</b>."
            )
        else:
            msg_text = (
                f"ℹ️ <b>Social Account Status Update</b>\n\n"
                f"Your <b>{plat_name}</b> account (<code>{html.escape(handle_val)}</code>) is marked as: <b>Pending Review</b>.\n"
                f"{custom_note}"
            )
        await send_telegram_message(res["chat_id"], msg_text)

    return {"success": True, "social": res}

@app.delete("/api/admin/socials/{account_id}")
async def delete_social(account_id: int, _: bool = Depends(get_current_admin)):
    success = await backend_db.delete_social_account(account_id)
    return {"success": success, "message": "Social account deleted"}

def detect_platform_from_url(url: str) -> str | None:
    u = (url or "").lower().strip()
    if "tiktok.com" in u:
        return "tiktok"
    if "youtube.com" in u or "youtu.be" in u:
        return "youtube"
    if "instagram.com" in u:
        return "instagram"
    if "facebook.com" in u or "fb.watch" in u or "fb.com" in u:
        return "facebook"
    if "twitter.com" in u or "x.com" in u:
        return "twitter"
    return None

# --- SUBMISSIONS CRUD ---
@app.get("/api/admin/submissions")
async def list_submissions(_: bool = Depends(get_current_admin)):
    return await backend_db.get_submissions()

@app.post("/api/admin/submissions")
async def create_submission(body: CreateSubmissionRequest, _: bool = Depends(get_current_admin)):
    clean_link = body.link.strip()
    if not (clean_link.startswith("http://") or clean_link.startswith("https://")) or len(clean_link) < 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter a valid video URL starting with https:// or http://",
        )

    detected = detect_platform_from_url(clean_link)
    platform = (body.platform or detected or "").strip().lower()
    if platform == "x":
        platform = "twitter"
    if platform not in ("youtube", "tiktok", "instagram", "facebook", "twitter"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not auto-detect platform from URL. Please select a platform (YouTube, TikTok, Instagram, Facebook, or Twitter/X).",
        )

    views_val = max(0, int(body.views or 0))
    if body.payment_amount is not None:
        pay_val = float(body.payment_amount)
    elif views_val > 0:
        rate = await backend_db.get_platform_rate(platform)
        pay_val = round((views_val / 1000.0) * rate, 2)
    else:
        pay_val = 0.0

    created = await backend_db.create_submission_by_admin(
        chat_id=body.chat_id,
        link=clean_link,
        platform=platform,
        caption=body.caption,
        views=views_val,
        payment_amount=pay_val,
        status=body.status,
        payment_status=body.payment_status,
    )
    if not created:
        raise HTTPException(status_code=404, detail="Clipper not found")

    return {"success": True, "submission": created, "message": f"Added {platform.title()} clip #{created['id']}"}

@app.put("/api/admin/submissions/{submission_id}")
async def update_submission(submission_id: int, body: UpdateSubmissionRequest, _: bool = Depends(get_current_admin)):
    if body.payment_status == "paid":
        exists, pay_info = await backend_db.get_submission_user_payment_details(submission_id)
        if not exists:
            raise HTTPException(status_code=404, detail=f"Submission #{submission_id} not found")
        if not pay_info:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot mark payment as made: this clipper has not submitted their payment details yet.",
            )

    res = await backend_db.update_submission(
        submission_id=submission_id,
        views=body.views,
        payment_amount=body.payment_amount,
        status=body.status,
        link=body.link,
        caption=body.caption,
        payment_status=body.payment_status,
    )
    if not res:
        raise HTTPException(status_code=404, detail=f"Submission #{submission_id} not found")

    # If notification is enabled, send Telegram alert directly
    if body.notify_user and res.get("chat_id"):
        caption_part = f"📝 <b>Caption:</b> <i>{html.escape(res['caption'])}</i>\n" if res.get("caption") else ""
        views_val = res.get("views", 0)
        pay_val = float(res.get("payment_amount", 0.0))
        status_title = str(res.get("status", "approved")).replace("_", " ").title()
        pay_status = res.get("payment_status", "pending")

        if pay_status == "paid":
            payout_dest = (res.get("payment_details") or "").strip()
            payout_dest_line = f"\n💳 <b>Sent to:</b> <code>{html.escape(payout_dest)}</code>" if payout_dest else ""
            msg_text = (
                f"💸 <b>Payment Completed for Submission #{submission_id}!</b>\n\n"
                f"📌 <b>Status:</b> <b>Approved & Paid</b>\n"
                f"🔗 <b>Link:</b> {html.escape(res.get('link', ''))}\n"
                f"{caption_part}"
                f"👁 <b>Views:</b> {views_val:,}\n"
                f"💰 <b>Payment Sent:</b> <b>{pay_val:,.2f} ETB</b>"
                f"{payout_dest_line}\n\n"
                f"Thank you for clipping! Keep submitting links to earn more! 🚀"
            )
        elif status_title == "Approved":
            msg_text = (
                f"📢 <b>Submission #{submission_id} Approved!</b>\n\n"
                f"📌 <b>Status:</b> <b>Approved</b>\n"
                f"🔗 <b>Link:</b> {html.escape(res.get('link', ''))}\n"
                f"{caption_part}"
                f"👁 <b>Views:</b> {views_val:,}\n"
                f"💰 <b>Earnings:</b> <b>{pay_val:,.2f} ETB</b> (⏳ <i>Pending Payment</i>)\n\n"
                f"Your payout will be processed to your saved payment details. You will receive a notification as soon as payment is sent!"
            )
        else:
            msg_text = (
                f"📢 <b>Submission #{submission_id} Updated by Admin!</b>\n\n"
                f"📌 <b>Status:</b> <b>{status_title}</b>\n"
                f"🔗 <b>Link:</b> {html.escape(res.get('link', ''))}\n"
                f"{caption_part}"
                f"👁 <b>Views:</b> {views_val:,}\n"
                f"💰 <b>Payment:</b> <b>{pay_val:,.2f} ETB</b>\n\n"
                f"Check your updated earnings under <b>📊 Stats</b>."
            )
        await send_telegram_message(res["chat_id"], msg_text)

    return {"success": True, "submission": res}

@app.post("/api/admin/submissions/{submission_id}/pay")
async def mark_submission_paid_endpoint(
    submission_id: int,
    body: MarkSubmissionPaidRequest = MarkSubmissionPaidRequest(),
    _: bool = Depends(get_current_admin),
):
    exists, pay_info = await backend_db.get_submission_user_payment_details(submission_id)
    if not exists:
        raise HTTPException(status_code=404, detail=f"Submission #{submission_id} not found")
    if not pay_info:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot mark payment as made: this clipper has not submitted their payment details yet.",
        )

    res = await backend_db.mark_submission_paid(submission_id)
    if not res:
        raise HTTPException(status_code=404, detail=f"Submission #{submission_id} not found")

    if body.notify_user and res.get("chat_id"):
        pay_val = float(res.get("payment_amount", 0.0))
        payout_dest = (res.get("payment_details") or "").strip()
        payout_dest_line = f"\n💳 <b>Sent to:</b> <code>{html.escape(payout_dest)}</code>" if payout_dest else ""
        custom_note_line = f"\n📝 <b>Note:</b> {html.escape(body.custom_message.strip())}\n" if body.custom_message and body.custom_message.strip() else ""

        msg_text = (
            f"💸 <b>Payment Completed!</b>\n\n"
            f"Great news! Your payout for <b>Submission #{submission_id}</b> has been transferred.\n"
            f"💰 <b>Amount Paid:</b> <b>{pay_val:,.2f} ETB</b>\n"
            f"👁 <b>Approved Views:</b> {res.get('views', 0):,}\n"
            f"🔗 <b>Link:</b> {html.escape(res.get('link', ''))}"
            f"{payout_dest_line}"
            f"{custom_note_line}\n"
            f"Thank you for clipping with us! Keep submitting links to earn more! 🚀"
        )
        await send_telegram_message(res["chat_id"], msg_text)

    return {"success": True, "submission": res, "message": f"Submission #{submission_id} marked as paid"}

@app.post("/api/admin/users/{chat_id}/pay-all")
async def mark_user_paid_endpoint(
    chat_id: int,
    body: MarkSubmissionPaidRequest = MarkSubmissionPaidRequest(),
    _: bool = Depends(get_current_admin),
):
    exists, pay_info = await backend_db.get_user_payment_details_str(chat_id)
    if not exists:
        raise HTTPException(status_code=404, detail="Clipper not found")
    if not pay_info:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot mark payment as made: this clipper has not submitted their payment details yet.",
        )

    res = await backend_db.mark_user_submissions_paid(chat_id)
    if res.get("affected", 0) == 0:
        return {"success": True, "affected": 0, "total_paid": 0.0, "message": "No pending submissions to pay"}

    if body.notify_user and chat_id:
        user_info = res.get("user") or {}
        payout_dest = (user_info.get("payment_details") or "").strip()
        payout_dest_line = f"\n💳 <b>Sent to:</b> <code>{html.escape(payout_dest)}</code>" if payout_dest else ""
        custom_note_line = f"\n📝 <b>Note:</b> {html.escape(body.custom_message.strip())}\n" if body.custom_message and body.custom_message.strip() else ""

        msg_text = (
            f"💸 <b>Payout Completed!</b>\n\n"
            f"Great news! Your pending payouts have been processed and transferred.\n"
            f"💰 <b>Total Amount Paid:</b> <b>{res['total_paid']:,.2f} ETB</b>\n"
            f"📁 <b>Clips Paid:</b> {res['affected']} submission(s)"
            f"{payout_dest_line}"
            f"{custom_note_line}\n"
            f"Thank you for your fantastic work! Keep submitting clips to earn more! 🚀"
        )
        await send_telegram_message(chat_id, msg_text)

    return {
        "success": True,
        "affected": res["affected"],
        "total_paid": res["total_paid"],
        "message": f"Successfully paid {res['affected']} submissions totaling {res['total_paid']:,.2f} ETB",
    }

@app.delete("/api/admin/submissions/{submission_id}")
async def delete_submission(submission_id: int, _: bool = Depends(get_current_admin)):
    success = await backend_db.delete_submission(submission_id)
    return {"success": success, "message": "Submission deleted"}

@app.post("/api/admin/submissions/{submission_id}/fetch-views")
async def fetch_submission_views_endpoint(submission_id: int, _: bool = Depends(get_current_admin)):
    sub = await backend_db.get_submission_by_id(submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail=f"Submission #{submission_id} not found")

    ok, views, msg = await fetch_video_views(sub["link"], sub["platform"])
    if not ok or views is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)

    rate = await backend_db.get_platform_rate(sub["platform"])
    calculated_payment = round((views / 1000.0) * rate, 2)
    is_paid = (sub.get("payment_status") == "paid")

    if not is_paid:
        await backend_db.update_submission(
            submission_id=submission_id,
            views=views,
            payment_amount=calculated_payment,
        )

    return {
        "success": True,
        "views": views,
        "rate_per_1000": rate,
        "payment_amount": float(sub["payment_amount"]) if is_paid else calculated_payment,
        "calculated_payment": calculated_payment,
        "is_paid": is_paid,
        "source": msg,
        "message": (
            f"Fetched {views:,} views (payout locked at {sub['payment_amount']:.2f} ETB because already paid)"
            if is_paid
            else f"Updated to {views:,} views → {calculated_payment:.2f} ETB ({msg})"
        ),
    }

@app.post("/api/admin/submissions/sync-views")
async def sync_all_submission_views(_: bool = Depends(get_current_admin)):
    subs = await backend_db.get_unpaid_submissions_for_sync()
    supported = [
        s for s in subs
        if any(k in (s.get("platform") or "").lower() for k in ("youtube", "tiktok", "facebook", "fb", "instagram", "ig", "twitter"))
        or (s.get("platform") or "").lower().strip() == "x"
        or any(k in (s.get("link") or "").lower() for k in ("youtube.com", "youtu.be", "tiktok.com", "facebook.com", "fb.watch", "fb.com", "instagram.com", "twitter.com", "x.com"))
    ]
    skipped = len(subs) - len(supported)

    sem = asyncio.Semaphore(3)

    async def fetch_one(s):
        async with sem:
            ok, views, msg = await fetch_video_views(s["link"], s["platform"])
            await asyncio.sleep(0.1)
            return s, ok, views, msg

    results = []
    if supported:
        results = await asyncio.gather(*(fetch_one(s) for s in supported))

    updated = 0
    failed = 0
    rates = await backend_db.get_platform_rates()

    for s, ok, views, msg in results:
        if not ok or views is None:
            failed += 1
            continue
        p = (s.get("platform") or "").lower().strip()
        if "youtube" in p or "youtu" in p:
            rate = rates.get("youtube", 60.0)
        elif "facebook" in p or p == "fb":
            rate = rates.get("facebook", 40.0)
        elif "instagram" in p or p == "ig":
            rate = rates.get("instagram", 40.0)
        elif "twitter" in p or p == "x":
            rate = rates.get("twitter", 45.0)
        else:
            rate = rates.get("tiktok", 60.0)
        new_pay = round((views / 1000.0) * rate, 2)
        await backend_db.update_submission(
            submission_id=s["id"],
            views=views,
            payment_amount=new_pay,
        )
        updated += 1

    if len(supported) == 0 and skipped == 0:
        summary_msg = "No approved unpaid clips to sync right now."
    elif updated > 0 and failed == 0 and skipped == 0:
        summary_msg = f"Updated views & payouts for {updated} approved clip(s)!"
    elif updated > 0:
        parts = [f"Updated {updated} clip(s)."]
        if failed > 0:
            parts.append(f"{failed} could not be fetched.")
        if skipped > 0:
            parts.append(f"{skipped} skipped.")
        summary_msg = " ".join(parts)
    elif failed > 0:
        summary_msg = f"Could not fetch views for {failed} clip(s). Please check them manually."
    else:
        summary_msg = f"Skipped {skipped} clip(s) (unsupported platform)."

    return {
        "success": True,
        "checked": len(supported),
        "updated": updated,
        "failed": failed,
        "skipped": skipped,
        "message": summary_msg,
    }

# --- TELEGRAM MESSAGING & BROADCAST ---
@app.post("/api/admin/send-message")
async def send_message_endpoint(body: SendMessageRequest, _: bool = Depends(get_current_admin)):
    msg = body.message.strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Message content cannot be empty")

    if body.chat_id is not None:
        ok = await send_telegram_message(body.chat_id, msg)
        if not ok:
            raise HTTPException(
                status_code=502,
                detail=f"Failed to deliver message to Telegram user (Chat ID: {body.chat_id}). Verify bot is started and not blocked."
            )
        return {"success": True, "sent": 1, "failed": 0, "total": 1, "target": "single"}
    else:
        chat_ids = await backend_db.get_all_chat_ids()
        if not chat_ids:
            return {"success": True, "sent": 0, "failed": 0, "total": 0, "target": "all"}

        sent = 0
        failed = 0
        for cid in chat_ids:
            try:
                ok = await send_telegram_message(cid, msg)
                if ok:
                    sent += 1
                else:
                    failed += 1
            except Exception:
                failed += 1
            await asyncio.sleep(0.04)

        return {
            "success": True,
            "sent": sent,
            "failed": failed,
            "total": len(chat_ids),
            "target": "all",
        }

# --- PLATFORM RATES ---
@app.get("/api/admin/rates")
async def get_platform_rates_endpoint(_: bool = Depends(get_current_admin)):
    rates = await backend_db.get_platform_rates()
    return {"rates": rates}

@app.put("/api/admin/rates")
async def update_platform_rates_endpoint(body: UpdateRatesRequest, _: bool = Depends(get_current_admin)):
    updated = await backend_db.update_platform_rates(body.rates)
    return {"success": True, "rates": updated}

# --- RESET CLIPPERS STATS ---
@app.post("/api/admin/reset-stats")
async def reset_clippers_stats_endpoint(body: ResetStatsRequest, _: bool = Depends(get_current_admin)):
    summary = await backend_db.reset_clippers_stats(chat_id=body.chat_id)

    if body.notify_users:
        default_msg = (
            "🔄 <b>Campaign Round Reset Notice</b>\n\n"
            "A new campaign round has started! Clipper views and earnings have been reset for the new cycle.\n\n"
            "Keep clipping and submitting your links to earn for this new round! 🚀"
        )
        msg = (body.broadcast_message or "").strip() or default_msg

        if body.chat_id is not None:
            await send_telegram_message(body.chat_id, msg)
        else:
            chat_ids = await backend_db.get_all_chat_ids()
            for cid in chat_ids:
                try:
                    await send_telegram_message(cid, msg)
                    await asyncio.sleep(0.04)
                except Exception:
                    pass

    target_str = "all clippers" if body.chat_id is None else f"clipper (Chat ID: {body.chat_id})"
    return {
        "success": True,
        "summary": summary,
        "message": f"Successfully reset views and payments for {target_str}",
    }

# --- OPTIONAL STATIC SERVING OF REACT DIST ---
frontend_dist = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Frontend", "dist")
if os.path.exists(frontend_dist):
    assets_dir = os.path.join(frontend_dist, "assets")
    if os.path.exists(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/")
    @app.get("/admin")
    async def serve_spa():
        return FileResponse(os.path.join(frontend_dist, "index.html"))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="0.0.0.0", port=PORT, reload=True)
