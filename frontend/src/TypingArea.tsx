import { useLayoutEffect, useRef, useState } from 'react';
import type { ComponentProps, RefObject } from 'react';

type Point = { node: Node; offset: number };

function mapText(editor: HTMLDivElement) {
  let text = '';
  const offsets = new WeakMap<Node, number[]>();
  const points: Point[] = [];
  function visit(node: Node) {
    if (node instanceof Text) {
      offsets.set(node, Array.from({ length: node.length + 1 }, (_, offset) => text.length + offset));
      for (let offset = 0; offset <= node.length; offset++) points[text.length + offset] = { node, offset };
      text += node.data;
      return;
    }
    const children = Array.from(node.childNodes);
    const boundaries: number[] = [];
    offsets.set(node, boundaries);
    children.forEach((child, offset) => {
      // Browsers represent a hard line break with a block, a BR, or a literal newline.
      // A final BR is a caret placeholder. A BR inside a new empty block is also a placeholder.
      const block = (element: Node | undefined) => element instanceof HTMLElement &&
        (element.tagName === 'DIV' || element.tagName === 'P');
      if (offset && (block(child) || block(children[offset - 1]))) {
        points[text.length] ??= { node, offset };
        text += '\n';
      }
      boundaries.push(text.length);
      points[text.length] ??= { node, offset };
      if (child instanceof HTMLBRElement && offset < children.length - 1) text += '\n';
      else visit(child);
    });
    boundaries.push(text.length);
    points[text.length] ??= { node, offset: children.length };
  }
  visit(editor);
  return { text, offsets, points };
}

export function readTypingArea(editor: HTMLDivElement) {
  const { text, offsets } = mapText(editor);
  const selection = window.getSelection();
  const range = selection?.rangeCount ? selection.getRangeAt(0) : undefined;
  return {
    value: text,
    start: range ? offsets.get(range.startContainer)?.[range.startOffset] ?? text.length : text.length,
    end: range ? offsets.get(range.endContainer)?.[range.endOffset] ?? text.length : text.length,
  };
}

export function selectTypingArea(editor: HTMLDivElement, start: number, end = start) {
  const { points } = mapText(editor);
  const first = points[Math.min(start, points.length - 1)];
  const last = points[Math.min(end, points.length - 1)];
  const range = document.createRange();
  range.setStart(first.node, first.offset);
  range.setEnd(last.node, last.offset);
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
}

export function writeTypingArea(editor: HTMLDivElement, value: string) {
  editor.textContent = value;
  if (value.endsWith('\n')) editor.append(document.createElement('br'));
}

export type TypingSuggestions = { position: number; word: string; replacements: string[]; selected: number };

type Props = ComponentProps<'div'> & {
  field: RefObject<HTMLDivElement | null>;
  value: string;
  readOnly: boolean;
  suggestions?: TypingSuggestions;
  onChoose: (index: number) => void;
};

export function TypingArea({ field, value, readOnly, suggestions, onChoose, ...props }: Props) {
  const wrapper = useRef<HTMLDivElement>(null);
  const [anchor, setAnchor] = useState<{ left: number; top: number }>();

  useLayoutEffect(() => {
    const editor = field.current!;
    if (readTypingArea(editor).value !== value) {
      writeTypingArea(editor, value);
    }
  }, [field, value]);

  useLayoutEffect(() => {
    const editor = field.current!;
    const container = wrapper.current!;
    if (!suggestions) {
      setAnchor(undefined);
      return;
    }
    const { position, word } = suggestions;
    function measure() {
      const { points } = mapText(editor);
      const first = points[position];
      const last = points[position + word.length];
      if (!first || !last) return;
      const range = document.createRange();
      range.setStart(first.node, first.offset);
      range.setEnd(last.node, last.offset);
      const rect = Array.from(range.getClientRects()).filter(rect => rect.width).at(-1);
      if (!rect) return;
      const bounds = container.getBoundingClientRect();
      setAnchor({ left: Math.max(0, rect.left - bounds.left), top: rect.bottom - bounds.top + 6 });
    }
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(container);
    return () => observer.disconnect();
  }, [field, value, suggestions?.position, suggestions?.word]);

  return <div className="typing-area" ref={wrapper}>
    <div {...props} id="typing" className="typing-surface" data-empty={!value || undefined} ref={field} role="textbox"
      contentEditable={readOnly ? false : 'plaintext-only'} suppressContentEditableWarning
      aria-multiline="true" aria-readonly={readOnly} aria-placeholder="Start typing here" tabIndex={0}
      spellCheck={false} autoCorrect="off" autoCapitalize="off" translate="no"
      aria-autocomplete="list" aria-controls={suggestions ? 'word-suggestions' : undefined}
      aria-activedescendant={suggestions ? `word-suggestion-${suggestions.selected}` : undefined} />
    {suggestions && anchor && <div className="word-popup" style={{ top: anchor.top, left: `min(${anchor.left}px, max(0px, 100% - 15rem))` }}>
      <ul id="word-suggestions" role="listbox" aria-label={`Corrections for ${suggestions.word}`}>
        {suggestions.replacements.map((replacement, index) =>
          <li key={replacement} id={`word-suggestion-${index}`} role="option"
            aria-selected={index === suggestions.selected} onPointerDown={event => event.preventDefault()}
            onClick={() => onChoose(index)}>{replacement}</li>)}
      </ul>
      <p aria-hidden="true">↑ ↓ Move · Tab Apply · Space Keep</p>
    </div>}
  </div>;
}
