/**
 * MDX renderer shared by the docs (apps/site) and the lessons (apps/learn).
 *
 * Compiles MDX on the server at build time (next-mdx-remote-client RSC), so
 * the static export ships HTML. Fenced code goes through Shiki; headings get
 * ids (rehype-slug, the same github-slugger the table of contents uses) and a
 * hover anchor; root-relative links are localised with `localizeHref` so a
 * translated page keeps the English link targets in its source.
 *
 * Shared file: identical copy in apps/site and apps/learn (components/mdx).
 */
import type { ComponentProps, ReactElement, ReactNode } from 'react';
import Link from 'next/link';
import { Link2 } from 'lucide-react';
import { MDXRemote } from 'next-mdx-remote-client/rsc';
import rehypeSlug from 'rehype-slug';
import remarkGfm from 'remark-gfm';

import { Callout, Note, Tip, Warning } from './Callout';
import { CodeBlock } from './CodeBlock';
import { Badge, Card, CardGrid, Endpoint, Figure, Kbd, Screenshot, Steps } from './Primitives';
import { Tab, Tabs } from './Tabs';

type HastNode = {
  type: string;
  tagName?: string;
  data?: { meta?: string | null };
  properties?: Record<string, unknown>;
  children?: HastNode[];
};

/** Copy a fence's meta string (```py title="x.py") onto the code element. */
function rehypeCodeMeta() {
  return (tree: HastNode) => {
    const walk = (node: HastNode) => {
      if (node.type === 'element' && node.tagName === 'code' && node.data?.meta) {
        node.properties = { ...(node.properties ?? {}), 'data-meta': node.data.meta };
      }
      node.children?.forEach(walk);
    };
    walk(tree);
  };
}

function metaTitle(meta: unknown): string | undefined {
  if (typeof meta !== 'string') return undefined;
  const m = /title="([^"]+)"/.exec(meta);
  return m?.[1];
}

function textOf(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textOf).join('');
  return '';
}

function Pre({ children }: { children?: ReactNode }) {
  const child = children as ReactElement<{ className?: string; children?: ReactNode; 'data-meta'?: string }> | undefined;
  if (child && typeof child === 'object' && 'props' in child) {
    const lang = (child.props.className ?? '').replace(/^language-/, '') || undefined;
    return <CodeBlock code={textOf(child.props.children)} lang={lang} title={metaTitle(child.props['data-meta'])} />;
  }
  return <pre>{children}</pre>;
}

function heading(Tag: 'h2' | 'h3' | 'h4') {
  return function Heading({ id, children, ...rest }: ComponentProps<'h2'>) {
    return (
      <Tag id={id} className="docs-heading group" {...rest}>
        {children}
        {id && (
          <a href={`#${id}`} className="docs-anchor" aria-label="Link to this section">
            <Link2 className="h-3.5 w-3.5" aria-hidden />
          </a>
        )}
      </Tag>
    );
  };
}

export type HrefLocalizer = (href: string) => string;

export function createMdxComponents(localizeHref: HrefLocalizer = (h) => h) {
  function A({ href = '', children, ...rest }: ComponentProps<'a'>) {
    if (href.startsWith('/')) {
      return (
        <Link href={localizeHref(href)} {...rest}>
          {children}
        </Link>
      );
    }
    return (
      <a href={href} {...rest}>
        {children}
      </a>
    );
  }
  function LocalCard(props: ComponentProps<typeof Card>) {
    return <Card {...props} href={props.href.startsWith('/') ? localizeHref(props.href) : props.href} />;
  }
  return {
    a: A,
    pre: Pre,
    h2: heading('h2'),
    h3: heading('h3'),
    h4: heading('h4'),
    table: (p: ComponentProps<'table'>) => (
      <div className="docs-table">
        <table {...p} />
      </div>
    ),
    Callout,
    Note,
    Tip,
    Warning,
    Tabs,
    Tab,
    Steps,
    Screenshot,
    Card: LocalCard,
    CardGrid,
    Kbd,
    Badge,
    Endpoint,
    Figure,
    CodeBlock,
  };
}

// MDX component maps are heterogeneous by nature.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type MdxComponents = Record<string, any>;

export async function MdxContent({ source, components }: { source: string; components: MdxComponents }) {
  return (
    <div className="docs-prose">
      <MDXRemote
        source={source}
        components={components}
        options={{
          mdxOptions: {
            format: 'mdx',
            remarkPlugins: [remarkGfm],
            rehypePlugins: [rehypeSlug, rehypeCodeMeta],
          },
        }}
      />
    </div>
  );
}
