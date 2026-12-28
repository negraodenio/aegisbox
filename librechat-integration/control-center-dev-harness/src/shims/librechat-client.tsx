import React from 'react';

export const Button = React.forwardRef<
  HTMLButtonElement,
  React.ButtonHTMLAttributes<HTMLButtonElement> & {
    asChild?: boolean;
    variant?: string;
    size?: string;
  }
>(function Button({ asChild, children, variant: _v, size: _s, ...props }, ref) {
  if (asChild && React.isValidElement(children)) {
    return React.cloneElement(children as React.ReactElement<Record<string, unknown>>, {
      ...props,
      ref,
    });
  }
  return (
    <button {...props} ref={ref}>
      {children}
    </button>
  );
});

export function Spinner({ className }: { className?: string }) {
  return <span aria-hidden="true" className={className} />;
}

export function TooltipAnchor({ render }: { side?: string; description?: string; render: React.ReactElement }) {
  return render;
}
