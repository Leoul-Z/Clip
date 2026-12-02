import html
import re
import httpx

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")

COMMON_DOMAIN_TYPOS = {
    "gmial.com": "gmail.com",
    "gmal.com": "gmail.com",
    "gmai.com": "gmail.com",
    "gnail.com": "gmail.com",
    "gmail.co": "gmail.com",
    "gmail.con": "gmail.com",
    "yaho.com": "yahoo.com",
    "yahooo.com": "yahoo.com",
    "yahho.com": "yahoo.com",
    "hotmal.com": "hotmail.com",
    "hotmial.com": "hotmail.com",
    "outlok.com": "outlook.com",
    "outloo.com": "outlook.com",
    "icoud.com": "icloud.com",
    "iclod.com": "icloud.com",
}

DISPOSABLE_EMAIL_DOMAINS = {
    "example.com", "example.org", "example.net", "test.com", "fake.com",
    "mailinator.com", "tempmail.com", "temp-mail.org", "guerrillamail.com",
    "guerrillamail.org", "10minutemail.com", "yopmail.com", "trashmail.com",
    "throwaway.email", "sharklasers.com", "getnada.com", "dispostable.com",
    "maildrop.cc", "emailondeck.com", "mohmal.com", "fakeinbox.com",
    "mintemail.com", "tempail.com", "burnermail.io", "inboxkitten.com",
}

async def verify_real_email(raw_email: str) -> tuple[bool, str]:
    """
    Validates email syntax, rejects disposable/fake/typo domains,
    and performs a live DNS MX record lookup to verify the domain can receive mail.
    Returns (is_valid, normalized_email_or_error_message).
    """
    email = (raw_email or "").strip().lower()

    if not email or len(email) > 100 or not EMAIL_REGEX.match(email):
        return (
            False,
            "❌ Invalid email format. Please enter a valid email address (e.g., <code>yourname@gmail.com</code>):",
        )

    local, domain = email.split("@", 1)
    if len(local) > 64 or ".." in local or ".." in domain or local.startswith(".") or local.endswith("."):
        return (
            False,
            "❌ Invalid email format. Please enter a valid email address (e.g., <code>yourname@gmail.com</code>):",
        )

    if domain in COMMON_DOMAIN_TYPOS:
        suggested = COMMON_DOMAIN_TYPOS[domain]
        return (
            False,
            f"⚠️ Did you mean <code>{html.escape(local)}@{suggested}</code>?\n"
            f"Please check your email spelling and send a valid email address:",
        )

    if domain in DISPOSABLE_EMAIL_DOMAINS:
        return (
            False,
            "❌ Temporary or fake email addresses are not allowed. Please enter the real email you used to register the account:",
        )

    # Live DNS MX check via DNS-over-HTTPS (Google DNS, fallback Cloudflare DNS)
    doh_urls = [
        ("https://dns.google/resolve", {"name": domain, "type": "MX"}),
        ("https://cloudflare-dns.com/dns-query", {"name": domain, "type": "MX"}),
    ]
    dns_checked = False
    async with httpx.AsyncClient(timeout=5.0) as client:
        for url, params in doh_urls:
            try:
                resp = await client.get(url, params=params, headers={"Accept": "application/dns-json"})
                if resp.status_code != 200:
                    continue
                data = resp.json()
                dns_checked = True
                status_code = data.get("Status")
                answers = data.get("Answer") or []
                # MX record type is 15; reject null MX ("0 .")
                has_valid_mx = any(
                    ans.get("type") == 15 and str(ans.get("data", "")).strip() not in ("", "0 .", ".")
                    for ans in answers
                )
                if status_code == 0 and has_valid_mx:
                    return True, email
                return (
                    False,
                    f"❌ The email domain <code>{html.escape(domain)}</code> does not appear to be a real, active email provider.\n"
                    f"Please enter a real email address (e.g., Gmail, Yahoo, Outlook):",
                )
            except Exception:
                continue

    # If both DNS-over-HTTPS providers are temporarily unreachable, allow valid-syntax email
    if not dns_checked:
        return True, email

    return True, email

def mask_username(username: str | None) -> str:
    """
    Masks a Telegram username so only the first 2-3 characters are visible
    and the remaining characters are masked with asterisks for privacy.
    Examples:
      '@johndoe'   -> '@joh****'
      '@alexander' -> '@ale******'
      '@sam'       -> '@sa*'
      '@ab'        -> '@ab***'
      None         -> 'Ano***'
    """
    if not username:
        return "Ano***"

    uname = username.strip()
    prefix = "@" if uname.startswith("@") else ""
    raw = uname[1:] if uname.startswith("@") else uname

    if len(raw) <= 2:
        return f"{prefix}{raw}***"
    elif len(raw) == 3:
        return f"{prefix}{raw[:2]}*"
    else:
        return f"{prefix}{raw[:3]}{'*' * (len(raw) - 3)}"

def format_user_data_card(
    target_user: dict, socials: list, submissions: list, is_admin: bool
) -> str:
    uname = target_user["telegram_username"]
    chat_id = target_user["chat_id"]
    views = target_user.get("views", 0)
    money = target_user.get("money", 0.0)
    payment_info = target_user.get("payment_details") or target_user.get("payment_info") or "Not provided"

    if socials:
        soc_lines = []
        for s in socials:
            if is_admin:
                soc_lines.append(
                    f"• <b>{html.escape(s['platform'].title())}:</b> <code>{html.escape(s['handle'])}</code> (Pass: <code>{html.escape(s['password'])}</code>)"
                )
            else:
                soc_lines.append(
                    f"• <b>{html.escape(s['platform'].title())}:</b> <code>{html.escape(s['handle'])}</code>"
                )
        social_info = "\n".join(soc_lines)
    else:
        social_info = "• <i>No social accounts linked</i>"

    if is_admin:
        sub_lines = []
        if submissions:
            for sub in submissions[:5]:
                cap_snippet = (
                    f" (📝 <i>{html.escape(sub['caption'])}</i>)"
                    if sub.get("caption")
                    else ""
                )
                plat_prefix = f"[{sub.get('platform', '').title()}] " if sub.get("platform") else ""
                sub_lines.append(
                    f"• #{sub['id']}: {plat_prefix}<a href=\"{html.escape(sub['link'])}\">{html.escape(sub['link'])}</a>{cap_snippet} | 👁 {sub.get('views', 0):,} | 💰 <b>{sub['payment']:,.2f} ETB</b> ({html.escape(sub['status'])})"
                )
        else:
            sub_lines.append("• <i>No submissions yet</i>")

        return (
            f"👤 <b>User Info: {html.escape(uname)}</b> (Admin View)\n\n"
            f"🆔 <b>Chat ID:</b> <code>{chat_id}</code>\n"
            f"👁 <b>Total Views:</b> <b>{views:,}</b>\n"
            f"💰 <b>Total Earnings:</b> <b>{money:,.2f} ETB</b>\n\n"
            f"💳 <b>Bank Account / Payment Details:</b>\n"
            f"<code>{html.escape(payment_info)}</code>\n\n"
            f"📱 <b>Linked Social Accounts:</b>\n"
            f"{social_info}\n\n"
            f"🔗 <b>Recent Submissions ({len(submissions)} total):</b>\n"
            + "\n".join(sub_lines)
            + "\n\n"
            f"⚙️ <b>Admin Actions:</b>\n"
            f"<code>/setpay &lt;id&gt; &lt;amount&gt; [views]</code>\n"
            f"<code>/setviews &lt;id&gt; &lt;views&gt;</code>\n"
            f"<code>/update {uname} views money</code>"
        )
    else:
        return (
            f"👤 <b>User Info: {html.escape(uname)}</b>\n\n"
            f"👁 <b>Total Views:</b> <b>{views:,}</b>\n"
            f"💰 <b>Total Earnings:</b> <b>{money:,.2f} ETB</b>\n\n"
            f"💳 <b>Bank Account / Payment Details:</b>\n"
            f"<code>{html.escape(payment_info)}</code>\n\n"
            f"📱 <b>Linked Social Accounts:</b>\n"
            f"{social_info}"
        )
