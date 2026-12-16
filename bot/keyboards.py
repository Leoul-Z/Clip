from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

def get_main_menu_keyboard() -> ReplyKeyboardMarkup:
    """
    Fixed persistent bottom reply keyboard.
    Stays permanently anchored at the bottom of the user's chat screen.
    """
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="📱 Link Social Account"),
                KeyboardButton(text="🔗 Submit Clip"),
            ],
            [
                KeyboardButton(text="📊 Stats"),
                KeyboardButton(text="🚀 Progress"),
            ],
            [
                KeyboardButton(text="💳 Payment"),
                KeyboardButton(text="📁 Submissions"),
            ],
            [
                KeyboardButton(text="🏆 Leaderboard"),
                KeyboardButton(text="💰 Rates / Payouts"),
            ],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Select an option below...",
    )

def get_main_reply_keyboard() -> ReplyKeyboardMarkup:
    return get_main_menu_keyboard()

def get_cancel_reply_keyboard() -> ReplyKeyboardMarkup:
    """
    Reply keyboard displayed when the bot is waiting for text input.
    Allows user to abort the input with one tap.
    """
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="❌ Cancel & Back to Menu")]
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Enter requested info or tap Cancel...",
    )

def get_main_menu_inline_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📱 Link Social Account", callback_data="menu_register"),
                InlineKeyboardButton(text="🔗 Submit Clip", callback_data="sub_new"),
            ],
            [
                InlineKeyboardButton(text="📊 Stats", callback_data="menu_stats"),
                InlineKeyboardButton(text="🚀 Progress", callback_data="menu_progress"),
            ],
            [
                InlineKeyboardButton(text="💳 Payment", callback_data="menu_payment"),
                InlineKeyboardButton(text="📁 Submissions", callback_data="menu_submissions"),
            ],
            [
                InlineKeyboardButton(text="🏆 Leaderboard", callback_data="menu_leaderboard"),
                InlineKeyboardButton(text="💰 Rates / Payouts", callback_data="menu_rates"),
            ],
        ]
    )

def get_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Back to Menu", callback_data="back_to_menu")]
        ]
    )

def get_platforms_keyboard(linked_platforms=None) -> InlineKeyboardMarkup:
    linked = set(p.lower() for p in (linked_platforms or []))
    tw_text = "🐦 Twitter ✅" if "twitter" in linked else "🐦 Twitter"
    yt_text = "📺 YouTube ✅" if "youtube" in linked else "📺 YouTube"
    tt_text = "🎵 TikTok ✅" if "tiktok" in linked else "🎵 TikTok"
    ig_text = "📸 Instagram ✅" if "instagram" in linked else "📸 Instagram"
    fb_text = "📘 Facebook ✅" if "facebook" in linked else "📘 Facebook"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=tw_text, callback_data="plat_twitter"),
                InlineKeyboardButton(text=yt_text, callback_data="plat_youtube"),
            ],
            [
                InlineKeyboardButton(text=tt_text, callback_data="plat_tiktok"),
                InlineKeyboardButton(text=ig_text, callback_data="plat_instagram"),
            ],
            [
                InlineKeyboardButton(text=fb_text, callback_data="plat_facebook"),
            ],
            [InlineKeyboardButton(text="🔙 Back to Menu", callback_data="back_to_menu")],
        ]
    )
