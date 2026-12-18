import React, { useState, useEffect } from 'react';

function detectPlatformFromUrl(url) {
  const u = (url || '').toLowerCase().trim();
  if (u.includes('tiktok.com')) return 'tiktok';
  if (u.includes('youtube.com') || u.includes('youtu.be')) return 'youtube';
  if (u.includes('instagram.com')) return 'instagram';
  if (u.includes('facebook.com') || u.includes('fb.watch') || u.includes('fb.com')) return 'facebook';
  if (u.includes('twitter.com') || u.includes('x.com')) return 'twitter';
  return '';
}

const PLATFORM_LABELS = {
  tiktok: { name: 'TikTok', badge: 'bg-neutral-900 text-white', symbol: '♪' },
  youtube: { name: 'YouTube', badge: 'bg-[#ff0000] text-white', symbol: '▶' },
  instagram: { name: 'Instagram', badge: 'bg-[#e1306c] text-white', symbol: '📸' },
  facebook: { name: 'Facebook', badge: 'bg-[#1877F2] text-white', symbol: 'f' },
  twitter: { name: 'Twitter / X', badge: 'bg-neutral-900 text-white', symbol: '𝕏' },
};

export default function AddSubmissionModal({
  isOpen,
  users = [],
  initialUser = null,
  rates = {},
  onClose,
  onCreate,
}) {
  const [chatId, setChatId] = useState('');
  const [link, setLink] = useState('');
  const [caption, setCaption] = useState('');
  const [manualPlatform, setManualPlatform] = useState('');
  const [views, setViews] = useState('0');
  const [status, setStatus] = useState('approved');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (isOpen) {
      if (initialUser?.chat_id) {
        setChatId(String(initialUser.chat_id));
      } else if (users.length > 0) {
        setChatId(String(users[0].chat_id));
      } else {
        setChatId('');
      }
      setLink('');
      setCaption('');
      setManualPlatform('');
      setViews('0');
      setStatus('approved');
      setError('');
    }
  }, [isOpen, initialUser, users]);

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === 'Escape' && isOpen) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const detectedPlatform = detectPlatformFromUrl(link);
  const activePlatform = detectedPlatform || manualPlatform;
  const platInfo = PLATFORM_LABELS[activePlatform];

  const viewsNum = Math.max(0, parseInt(views, 10) || 0);
  const rate = activePlatform ? (rates?.[activePlatform] ?? 50.0) : 0;
  const estimatedPay = activePlatform ? ((viewsNum / 1000) * rate).toFixed(2) : '0.00';

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');

    if (!chatId) {
      setError('Please select a clipper.');
      return;
    }
    const cleanLink = link.trim();
    if (!cleanLink.startsWith('http://') && !cleanLink.startsWith('https://')) {
      setError('Please enter a valid video link starting with https:// or http://');
      return;
    }
    if (!activePlatform) {
      setError('Could not detect the platform from this link. Please select it below.');
      return;
    }

    setLoading(true);
    try {
      await onCreate({
        chat_id: Number(chatId),
        link: cleanLink,
        caption: caption.trim() || undefined,
        platform: activePlatform,
        views: viewsNum,
        status,
      });
      onClose();
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to add clip.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-neutral-900/40 backdrop-blur-xs flex items-center justify-center p-4 animate-fade-in"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex w-full max-w-[520px] flex-col overflow-hidden rounded-lg bg-default-background shadow-md border border-neutral-border max-h-[95vh] overflow-y-auto">
        {/* Header */}
        <div className="flex w-full items-start justify-between gap-3 px-5 sm:px-6 pt-5 pb-4 border-b border-solid border-neutral-100">
          <div className="flex flex-col gap-0.5">
            <span className="text-heading-3 font-heading-3 text-default-font">
              Add Clip for Clipper
            </span>
            <span className="text-caption font-caption text-subtext-color">
              Platform is detected automatically from the video link
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="flex h-8 w-8 flex-none items-center justify-center rounded-sm hover:bg-neutral-100 text-neutral-500 cursor-pointer"
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit} className="flex flex-col gap-4 px-5 sm:px-6 py-5">
          {error && (
            <div className="rounded-md bg-error-50 border border-error-200 px-3 py-2 text-caption font-caption text-error-700">
              {error}
            </div>
          )}

          {/* Clipper Selector */}
          <div className="flex flex-col gap-1.5">
            <label className="text-caption-bold font-caption-bold text-neutral-700">
              Clipper
            </label>
            <select
              value={chatId}
              onChange={(e) => setChatId(e.target.value)}
              className="w-full rounded-sm border border-solid border-neutral-300 bg-white px-3 py-2 text-body font-body text-default-font outline-none focus:border-brand-primary"
              required
            >
              {users.length === 0 ? (
                <option value="">No clippers registered yet</option>
              ) : (
                users.map((u) => (
                  <option key={u.chat_id} value={String(u.chat_id)}>
                    {u.telegram_username || 'Anonymous'} (ID {u.chat_id})
                  </option>
                ))
              )}
            </select>
          </div>

          {/* Video Link + Auto-Detected Platform Badge */}
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between gap-2">
              <label className="text-caption-bold font-caption-bold text-neutral-700">
                Video Link
              </label>
              {platInfo ? (
                <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-bold ${platInfo.badge}`}>
                  <span>{platInfo.symbol}</span>
                  <span>Detected: {platInfo.name}</span>
                </span>
              ) : link.trim() ? (
                <span className="text-[11px] font-medium text-amber-700 bg-amber-50 border border-amber-200 rounded-full px-2 py-0.5">
                  Select platform below
                </span>
              ) : null}
            </div>
            <input
              type="url"
              value={link}
              onChange={(e) => setLink(e.target.value)}
              placeholder="https://www.tiktok.com/... or https://www.instagram.com/reel/..."
              className="w-full rounded-sm border border-solid border-neutral-300 px-3 py-2 text-monospace-body font-monospace-body text-default-font outline-none focus:border-brand-primary"
              required
            />
          </div>

          {/* Fallback Platform Selector if link is a custom/unrecognized domain */}
          {link.trim() && !detectedPlatform && (
            <div className="flex flex-col gap-1.5">
              <label className="text-caption-bold font-caption-bold text-neutral-700">
                Platform
              </label>
              <select
                value={manualPlatform}
                onChange={(e) => setManualPlatform(e.target.value)}
                className="w-full rounded-sm border border-solid border-neutral-300 bg-white px-3 py-2 text-body font-body text-default-font outline-none focus:border-brand-primary"
              >
                <option value="">Select platform...</option>
                <option value="tiktok">TikTok</option>
                <option value="instagram">Instagram</option>
                <option value="youtube">YouTube</option>
                <option value="facebook">Facebook</option>
                <option value="twitter">Twitter / X</option>
              </select>
            </div>
          )}

          {/* Caption */}
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between">
              <label className="text-caption-bold font-caption-bold text-neutral-700">
                Caption
              </label>
              <span className="text-caption font-caption text-neutral-400">Optional</span>
            </div>
            <textarea
              rows={2}
              value={caption}
              onChange={(e) => setCaption(e.target.value)}
              placeholder="Caption the clipper posted with this video"
              className="w-full rounded-sm border border-solid border-neutral-300 px-3 py-2 text-body font-body text-default-font outline-none focus:border-brand-primary resize-none"
            />
          </div>

          {/* Views & Status */}
          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1.5">
              <label className="text-caption-bold font-caption-bold text-neutral-700">
                Views (optional)
              </label>
              <input
                type="number"
                min="0"
                step="1"
                value={views}
                onChange={(e) => setViews(e.target.value)}
                className="w-full rounded-sm border border-solid border-neutral-300 px-3 py-2 text-monospace-body font-monospace-body text-default-font outline-none focus:border-brand-primary"
              />
              {activePlatform && (
                <span className="text-[11px] text-subtext-color">
                  Payout: <strong className="text-brand-700">{estimatedPay} ETB</strong> ({rate} / 1K)
                </span>
              )}
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-caption-bold font-caption-bold text-neutral-700">
                Status
              </label>
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value)}
                className="w-full rounded-sm border border-solid border-neutral-300 bg-white px-3 py-2 text-body font-body text-default-font outline-none focus:border-brand-primary"
              >
                <option value="approved">Approved</option>
                <option value="pending">Pending</option>
                <option value="under_review">In review</option>
              </select>
            </div>
          </div>

          {/* Footer */}
          <div className="flex items-center justify-end gap-2 pt-3 border-t border-neutral-100">
            <button
              type="button"
              onClick={onClose}
              className="rounded-sm border border-solid border-neutral-border bg-white px-3.5 py-2 text-body font-body text-neutral-700 hover:bg-neutral-50 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={loading || users.length === 0}
              className="rounded-sm bg-brand-primary hover:bg-brand-600 px-4 py-2 text-body-bold font-body-bold text-white shadow-xs transition cursor-pointer disabled:opacity-50"
            >
              {loading ? 'Adding...' : 'Add clip'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
