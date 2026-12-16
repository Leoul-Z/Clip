import html
from contextlib import suppress
from aiogram import types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from bot.database import db
from bot.keyboards import (
    get_back_keyboard,
    get_cancel_reply_keyboard,
    get_main_menu_keyboard,
    get_main_reply_keyboard,
    get_platforms_keyboard,
)
from bot.states import BotStates
from bot.utils import mask_username

MENU_BUTTON_TEXTS = {
    "📱 Link Social Account", "📱 Link Account",
    "🔗 Submit Clip", "🔗 Submit Link", "➕ Submit New Link",
    "📊 Stats", "📊 My Stats",
    "🚀 Progress", "🚀 Payout Progress",
    "💳 Payment", "💳 Payment Details",
    "📁 Submissions", "📁 My Submissions", "🔗 Submission Links",
    "🏆 Leaderboard", "🏆 Leaderboards",
    "💰 Rates / Payouts", "💰 Rates", "💰 Payout Rates",
    "❌ Cancel & Back to Menu", "❌ Cancel", "🔙 Back to Menu", "🏠 Main Menu",
}

# --- VIEW RENDERERS ---

async def render_register_view(chat_id: int):
    existing = await db.get_user_social_accounts_full(chat_id)
    linked_platforms = [acc["platform"] for acc in existing]

    def status_badge(st):
        st = (st or "approved").lower()
        if st == "pending":
            return " ⏳ <i>(Pending Review)</i>"
        elif st == "rejected":
            return " ❌ <i>(Rejected)</i>"
        return " ✅ <i>(Approved)</i>"

    if len(linked_platforms) >= 5:
        lines = ["📱 <b>Your Linked Accounts:</b>\n"]
        for acc in existing:
            lines.append(
                f"• <b>{html.escape(acc['platform'].title())}:</b> <code>{html.escape(acc['handle'])}</code>{status_badge(acc.get('status'))}"
            )
        lines.append(
            "\n✅ <i>You have linked all 5 available platforms (limit: 1 per platform).</i>"
        )
        return "\n".join(lines), get_back_keyboard()
    else:
        lines = [
            "Select a social media platform to link (limit: <b>1 per platform</b>):"
        ]
        if linked_platforms:
            lines.append("\n<b>Already linked:</b>")
            for acc in existing:
                lines.append(
                    f"• <b>{html.escape(acc['platform'].title())}:</b> <code>{html.escape(acc['handle'])}</code>{status_badge(acc.get('status'))}"
                )
        return "\n".join(lines), get_platforms_keyboard(linked_platforms)

async def render_stats_view(chat_id: int):
    user = await db.get_user(chat_id)
    if not user:
        return "Please type /start to register your account first.", get_main_menu_keyboard()

    username = user["telegram_username"]
    total_views = user["views"]
    total_money = user["money"]
    paid_money = float(user.get("paid_money", 0.0) or 0.0)
    pending_money = float(user.get("pending_money", 0.0) or 0.0)
    username_str = html.escape(username or "User")

    platform_stats = await db.get_user_platform_stats(chat_id)

    platform_icons = {
        "tiktok": "🎵",
        "youtube": "▶️",
        "instagram": "📸",
        "twitter": "𝕏",
        "facebook": "📘",
    }

    lines = [
        f"📊 <b>Your Stats</b> (<i>{username_str}</i>)\n",
        f"👁 Total Views: <b>{total_views:,}</b>",
        f"💰 Total Earnings: <b>{total_money:,.2f} ETB</b>",
        f"   ✅ Paid: <b>{paid_money:,.2f} ETB</b> | ⏳ Pending: <b>{pending_money:,.2f} ETB</b>\n",
        "━━━━━━━━━━━━━━━━━━",
        "📱 <b>Stats by Platform:</b>",
    ]

    if platform_stats:
        for ps in platform_stats:
            p_raw = (ps.get("platform") or "").lower()
            icon = platform_icons.get(p_raw, "🌐")
            p_name = p_raw.capitalize() if p_raw != "twitter" else "Twitter / X"
            p_views = ps.get("views", 0)
            p_money = float(ps.get("money", 0.0))
            lines.append(
                f"{icon} <b>{p_name}:</b>\n"
                f"   👁 Views: <b>{p_views:,}</b> | 💰 <b>{p_money:,.2f} ETB</b>"
            )
    else:
        lines.append("• <i>No linked platform activity yet. Link your socials to track stats!</i>")

    return "\n".join(lines), get_back_keyboard()

async def render_progress_view(chat_id: int):
    user = await db.get_user(chat_id)
    if not user:
        return "Please type /start to register your account first.", get_main_menu_keyboard()

    views = user["views"]
    goal = 50000
    percent = min(100.0, (views / goal) * 100)
    status = (
        "✅ <b>Eligible for Payout!</b>"
        if views >= goal
        else f"❌ Needs <b>{goal - views:,}</b> more views for payout."
    )
    filled = int(percent // 10)
    progress_bar = "█" * filled + "░" * (10 - filled)
    text = (
        f"🚀 <b>Payout Progress</b>\n\n"
        f"Progress: [{progress_bar}] {percent:.1f}%\n"
        f"Current Views: <b>{views:,} / {goal:,}</b>\n\n"
        f"Status: {status}"
    )
    return text, get_back_keyboard()

async def render_payment_view(chat_id: int):
    details = await db.get_user_payment_details(chat_id)
    if details:
        formatted_lines = [f"{i}. <code>{html.escape(d)}</code>" for i, d in enumerate(details, 1)]
        msg_text = (
            "💳 <b>Your Saved Payment Details:</b>\n\n"
            + "\n".join(formatted_lines)
            + "\n\n💡 <i>You can save multiple payment methods (e.g. CBE, Telebirr, Abyssinia, Awash, etc.). Admin will use these for your payouts.</i>"
        )
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="➕ Add Another Payment Method", callback_data="pay_add")],
                [InlineKeyboardButton(text="🔄 Replace All Details", callback_data="pay_replace")],
                [InlineKeyboardButton(text="🔙 Back to Menu", callback_data="back_to_menu")],
            ]
        )
        return msg_text, keyboard
    else:
        msg_text = (
            "💳 <b>Payment Details</b>\n\n"
            "You have not added any payment details yet.\n\n"
            "Tap <b>➕ Set Payment Details</b> below to add your bank account or wallet (CBE, Telebirr, etc.):"
        )
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="➕ Set Payment Details", callback_data="pay_add")],
                [InlineKeyboardButton(text="🔙 Back to Menu", callback_data="back_to_menu")],
            ]
        )
        return msg_text, keyboard

async def render_submissions_view(chat_id: int):
    user = await db.get_user(chat_id)
    if not user:
        return "Please type /start to register your account first.", get_main_menu_keyboard()

    submissions = await db.get_user_submissions(chat_id)
    if not submissions:
        text = (
            "📁 <b>Your Submission Links</b>\n\n"
            "You have not submitted any links yet.\n\n"
            "Tap <b>🔗 Submit Clip</b> on your keyboard or below to submit your video link for payment!"
        )
    else:
        lines = ["📁 <b>Your Submission Links</b>\n"]
        total_payout = 0.0
        total_views = 0
        for idx, sub in enumerate(submissions[:15], 1):
            link = sub["link"]
            payment = sub.get("payment", 0.0)
            views = sub.get("views", 0)
            status = sub.get("status", "pending")
            pay_status = sub.get("payment_status", "pending")
            plat = sub.get("platform", "Social").title()
            handle = sub.get("handle", "")
            total_payout += payment
            total_views += views
            caption_str = (
                f"\n   📝 <b>Caption:</b> <i>{html.escape(sub['caption'])}</i>"
                if sub.get("caption")
                else ""
            )
            if status == "approved":
                if pay_status == "paid":
                    status_display = "Approved (✅ <b>Paid</b>)"
                else:
                    status_display = "Approved (⏳ <b>Pending Payment</b>)"
            elif status == "under_review":
                status_display = "In Review"
            elif status == "rejected":
                status_display = "Rejected"
            else:
                status_display = "Pending Review"

            lines.append(
                f"{idx}. 🔗 <a href=\"{html.escape(link)}\">Submission #{sub['id']}</a> ({plat}: <code>{html.escape(handle)}</code>)"
                f"{caption_str}\n"
                f"   👁 <b>Views:</b> {views:,} | 💰 <b>Payment:</b> {payment:,.2f} ETB\n"
                f"   📌 <b>Status:</b> {status_display}"
            )
        lines.append(f"\n💵 <b>Total Approved Earnings:</b> <b>{total_payout:,.2f} ETB</b>")
        lines.append(f"👁 <b>Total Views:</b> <b>{total_views:,}</b>")
        text = "\n".join(lines)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Submit New Link", callback_data="sub_new")],
            [InlineKeyboardButton(text="🔙 Back to Menu", callback_data="back_to_menu")],
        ]
    )
    return text, keyboard

async def render_leaderboard_view():
    top_clippers = await db.get_leaderboard(limit=10)
    if not top_clippers:
        text = (
            "🏆 <b>Clippers Campaign Leaderboard</b>\n\n"
            "No clippers have registered yet.\n"
            "Start submitting clips to take the #1 spot!"
        )
    else:
        medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
        lines = [
            "🏆 <b>Clippers Campaign Leaderboard</b>",
            f"<i>Top {len(top_clippers)} registered clippers:</i>\n",
        ]
        for idx, clipper in enumerate(top_clippers):
            medal = medals[idx] if idx < len(medals) else f"<b>{idx+1}.</b>"
            raw_uname = clipper.get("telegram_username")
            masked = mask_username(raw_uname)
            views = clipper["views"]
            money = clipper["money"]
            lines.append(
                f"{medal} <b>{html.escape(masked)}</b>\n"
                f"   👁 Views: <b>{views:,}</b> | 💰 Earnings: <b>{money:,.2f} ETB</b>\n"
            )
        lines.append("🔥 <i>Keep clipping and posting to climb the ranks!</i>")
        text = "\n".join(lines)

    return text, get_back_keyboard()

async def render_rates_view():
    rates = await db.get_platform_rates()
    yt = rates.get("youtube", 60.0)
    tt = rates.get("tiktok", 60.0)
    tw = rates.get("twitter", 45.0)
    ig = rates.get("instagram", 40.0)
    fb = rates.get("facebook", 40.0)

    rates_text = (
        "💰 <b>Official Campaign Payout Rates</b>\n"
        "<i>Earnings are paid in Ethiopian Birr (ETB) per 1,000 verified views:</i>\n\n"
        f"📺 <b>YouTube:</b> <code>{yt:,.2f} ETB</code> / 1,000 views\n"
        f"🎵 <b>TikTok:</b> <code>{tt:,.2f} ETB</code> / 1,000 views\n"
        f"🐦 <b>Twitter / X:</b> <code>{tw:,.2f} ETB</code> / 1,000 views\n"
        f"📸 <b>Instagram:</b> <code>{ig:,.2f} ETB</code> / 1,000 views\n"
        f"📘 <b>Facebook:</b> <code>{fb:,.2f} ETB</code> / 1,000 views\n\n"
        "💡 <b>How it works:</b>\n"
        "• Link your accounts under <b>📱 Link Social Account</b>\n"
        "• Post clips and submit video links under <b>🔗 Submit Clip</b>\n"
        "• Payout is automatically calculated based on verified views!"
    )
    return rates_text, get_back_keyboard()

# --- KEYBOARD & CALLBACK ROUTERS ---

async def handle_menu_option(message: types.Message, option_text: str, state: FSMContext):
    """
    Handles user tapping fixed reply keyboard buttons.
    """
    chat_id = message.chat.id
    opt = option_text.strip()

    if opt in ["📱 Link Social Account", "📱 Link Account"]:
        await state.set_state(BotStates.main_menu)
        text, markup = await render_register_view(chat_id)
        await message.answer(text, reply_markup=markup)

    elif opt in ["🔗 Submit Clip", "🔗 Submit Link", "➕ Submit New Link", "sub_new"]:
        user_socials = await db.get_user_social_accounts_full(chat_id)
        if not user_socials:
            await state.set_state(BotStates.main_menu)
            await message.answer(
                "⚠️ <b>No Linked Social Account!</b>\n\n"
                "You must link at least one social media account before you can submit video links.\n\n"
                "Please tap <b>📱 Link Social Account</b> on your keyboard to connect an account first.",
                reply_markup=get_main_reply_keyboard(),
            )
            return

        await state.set_state(BotStates.entering_submission_link)
        await message.answer(
            "🔗 <b>Submit Video Clip</b>\n\n"
            "Please send the link to your video or clip (TikTok, YouTube, Instagram, Facebook, or Twitter):\n\n"
            "<i>(Tap Cancel below at any time to return to menu)</i>",
            reply_markup=get_cancel_reply_keyboard(),
        )

    elif opt in ["📊 Stats", "📊 My Stats"]:
        await state.set_state(BotStates.main_menu)
        text, markup = await render_stats_view(chat_id)
        await message.answer(text, reply_markup=markup)

    elif opt in ["🚀 Progress", "🚀 Payout Progress"]:
        await state.set_state(BotStates.main_menu)
        text, markup = await render_progress_view(chat_id)
        await message.answer(text, reply_markup=markup)

    elif opt in ["💳 Payment", "💳 Payment Details"]:
        await state.set_state(BotStates.main_menu)
        text, markup = await render_payment_view(chat_id)
        await message.answer(text, reply_markup=markup)

    elif opt in ["📁 Submissions", "📁 My Submissions", "🔗 Submission Links"]:
        await state.set_state(BotStates.main_menu)
        text, markup = await render_submissions_view(chat_id)
        await message.answer(text, reply_markup=markup, disable_web_page_preview=True)

    elif opt in ["🏆 Leaderboard", "🏆 Leaderboards"]:
        await state.set_state(BotStates.main_menu)
        text, markup = await render_leaderboard_view()
        await message.answer(text, reply_markup=markup)

    elif opt in ["💰 Rates / Payouts", "💰 Rates", "💰 Payout Rates"]:
        await state.set_state(BotStates.main_menu)
        text, markup = await render_rates_view()
        await message.answer(text, reply_markup=markup)

    elif opt in ["❌ Cancel & Back to Menu", "❌ Cancel", "🔙 Back to Menu", "🏠 Main Menu"]:
        await state.clear()
        await state.set_state(BotStates.main_menu)
        await message.answer(
            "🏠 <b>Main Menu</b>\n\nChoose an option from the keyboard below:",
            reply_markup=get_main_reply_keyboard(),
        )

async def menu_text_router(message: types.Message, state: FSMContext):
    """
    Message handler for persistent reply keyboard taps.
    """
    await handle_menu_option(message, message.text or "", state)

async def disallowed_message_handler(message: types.Message, state: FSMContext):
    """
    Blocks arbitrary text messages from users when not in an active input flow.
    Deletes the unauthorized message to keep the chat tidy, and re-presents the fixed keyboard.
    """
    with suppress(Exception):
        await message.delete()

    await state.set_state(BotStates.main_menu)
    await message.answer(
        "⚠️ <b>Sending direct messages is not allowed.</b>\n\n"
        "Please use the menu buttons on your keyboard below to navigate, view stats, submit clips, or manage your accounts.",
        reply_markup=get_main_reply_keyboard(),
    )

async def menu_callback_router(callback: types.CallbackQuery, state: FSMContext):
    """
    Callback router for inline buttons.
    """
    data = callback.data
    chat_id = callback.message.chat.id
    await callback.answer()

    with suppress(TelegramBadRequest):
        if data == "menu_register":
            text, markup = await render_register_view(chat_id)
            await callback.message.edit_text(text, reply_markup=markup)

        elif data == "menu_stats":
            text, markup = await render_stats_view(chat_id)
            await callback.message.edit_text(text, reply_markup=markup)

        elif data == "menu_progress":
            text, markup = await render_progress_view(chat_id)
            await callback.message.edit_text(text, reply_markup=markup)

        elif data == "menu_payment":
            text, markup = await render_payment_view(chat_id)
            await callback.message.edit_text(text, reply_markup=markup)

        elif data == "pay_add":
            await state.set_state(BotStates.entering_payment)
            await state.update_data(payment_mode="add")
            await callback.message.answer(
                "➕ <b>Add Another Payment Detail:</b>\n\n"
                "Please enter your bank or wallet account number (e.g. CBE, Telebirr):\n\n"
                "<i>Examples:</i>\n"
                "• <code>Telebirr: 0911223344</code>\n"
                "• <code>CBE: 100012345678</code>",
                reply_markup=get_cancel_reply_keyboard(),
            )

        elif data == "pay_replace":
            await state.set_state(BotStates.entering_payment)
            await state.update_data(payment_mode="replace")
            await callback.message.answer(
                "🔄 <b>Replace All Payment Details:</b>\n\n"
                "Send your new bank or wallet details. This will replace your previous entries:\n\n"
                "<i>Example:</i> <code>CBE: 100012345678</code>",
                reply_markup=get_cancel_reply_keyboard(),
            )

        elif data == "menu_submissions":
            text, markup = await render_submissions_view(chat_id)
            await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)

        elif data == "menu_leaderboard":
            text, markup = await render_leaderboard_view()
            await callback.message.edit_text(text, reply_markup=markup)

        elif data == "menu_rates":
            text, markup = await render_rates_view()
            await callback.message.edit_text(text, reply_markup=markup)

        elif data == "sub_new":
            user_socials = await db.get_user_social_accounts_full(chat_id)
            if not user_socials:
                await callback.message.edit_text(
                    "⚠️ <b>No Linked Social Account!</b>\n\n"
                    "You must link at least one social media account before you can submit video links.\n\n"
                    "Please tap <b>📱 Link Social Account</b> below to connect your account:",
                    reply_markup=InlineKeyboardMarkup(
                        inline_keyboard=[
                            [InlineKeyboardButton(text="📱 Link Social Account", callback_data="menu_register")],
                            [InlineKeyboardButton(text="🔙 Back to Menu", callback_data="back_to_menu")],
                        ]
                    ),
                )
                return

            await state.set_state(BotStates.entering_submission_link)
            await callback.message.answer(
                "🔗 <b>Submit Video Clip</b>\n\n"
                "Please send the link to your video or clip (TikTok, YouTube, Instagram, or Twitter):",
                reply_markup=get_cancel_reply_keyboard(),
            )

        elif data == "back_to_menu":
            await state.set_state(BotStates.main_menu)
            await callback.message.edit_text(
                "Main Menu:",
                reply_markup=get_main_menu_keyboard(),
            )
