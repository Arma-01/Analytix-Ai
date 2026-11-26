const VARIANTS = {
  success: {
    classes: 'bg-success-container text-on-success-container border-success',
    icon: 'check_circle',
  },
  warning: {
    classes: 'bg-warning-container text-on-warning-container border-warning',
    icon: 'warning',
  },
  error: {
    classes: 'bg-error-container text-on-error-container border-error',
    icon: 'error',
  },
  info: {
    classes: 'bg-primary-container text-on-primary-container border-primary',
    icon: 'info',
  },
  neutral: {
    classes: 'bg-surface-container text-on-surface-variant border-outline-variant',
    icon: null,
  },
};

export function Badge({ variant = 'neutral', icon, children, className = '' }) {
  const style = VARIANTS[variant] || VARIANTS.neutral;
  const resolvedIcon = icon !== undefined ? icon : style.icon;

  return (
    <span
      role="status"
      className={`inline-flex items-center gap-xs px-sm py-xs rounded-full border font-label text-label-sm whitespace-nowrap ${style.classes} ${className}`}
    >
      {resolvedIcon && (
        <span className="material-symbols-outlined text-label-lg" aria-hidden="true">
          {resolvedIcon}
        </span>
      )}
      <span>{children}</span>
    </span>
  );
}
