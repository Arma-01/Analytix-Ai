export function Card({ children, className = '', interactive = false }) {
  return (
    <article
      className={`bg-surface border border-outline-variant rounded-md p-lg ${
        interactive
          ? 'hover:bg-surface-container hover:border-primary transition-colors duration-state-change'
          : ''
      } ${className}`}
    >
      {children}
    </article>
  );
}
