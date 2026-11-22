import { useState, type InputHTMLAttributes } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { useTranslation } from 'react-i18next';

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, 'type'> & {
  /** Controlled visibility; omit to let the field keep its own state. */
  shown?: boolean;
  onShownChange?: (shown: boolean) => void;
};

/** Password input with a show/hide eye toggle (same look as Signup). */
export function PasswordInput({ shown, onShownChange, className = 'input', ...rest }: Props) {
  const { t } = useTranslation('auth');
  const [own, setOwn] = useState(false);
  const show = shown ?? own;
  const toggle = () => (onShownChange ? onShownChange(!show) : setOwn(!show));
  return (
    <div className="relative">
      <input {...rest} type={show ? 'text' : 'password'} className={`${className} pr-10`} />
      <button
        type="button"
        aria-label={show ? t('signup.hidePassword') : t('signup.showPassword')}
        onClick={toggle}
        className="absolute inset-y-0 right-0 flex w-10 items-center justify-center text-ink-500 hover:text-ink-900 dark:hover:text-ink-50"
      >
        {show ? <EyeOff size={16} /> : <Eye size={16} />}
      </button>
    </div>
  );
}
