import {useId, useLayoutEffect, useRef, useState} from 'react';
import type {Description} from '../../shared/catalog';

export function synopsisText(item: Description) {
    return (item.synopsis ?? item.description ?? '').trim();
}

function FullSynopsis({name, text, notes, close}: {
    name: string; text: string; notes: string[]; close: () => void;
}) {
    const dialog = useRef<HTMLDialogElement>(null);
    const heading = useId();
    useLayoutEffect(() => { dialog.current?.showModal(); }, []);

    return <dialog ref={dialog} className="nf-full-synopsis" aria-labelledby={heading} onClose={close}>
        <header>
            <h2 id={heading}>{name}</h2>
            <form method="dialog"><button type="submit" className="nf-description-toggle">Show less</button></form>
        </header>
        {text && <p className="nf-full-story">{text}</p>}
        {!!notes.length && <section className="nf-synopsis-notes">
            <h3>Source and notes</h3>
            {notes.map((note, index) => <p key={index}>{note}</p>)}
        </section>}
    </dialog>;
}

export function SynopsisPreview({item, name, className, episode = false}: {
    item: Description; name: string; className: string; episode?: boolean;
}) {
    const text = synopsisText(item);
    const notes = item.description_notes ?? [];
    const paragraph = useRef<HTMLParagraphElement>(null);
    const [clipped, setClipped] = useState(false);
    const [open, setOpen] = useState(false);

    useLayoutEffect(() => {
        const element = paragraph.current;
        if (!element) return;
        const measure = () => setClipped(element.scrollHeight > element.clientHeight + 1);
        const observer = new ResizeObserver(measure);
        observer.observe(element);
        measure();
        return () => observer.disconnect();
    }, [text]);

    return <>
        {text && <p className={className + ' nf-synopsis-limit'} ref={paragraph}>{text}</p>}
        {(clipped || notes.length > 0) && <button type="button" className="nf-description-toggle"
            aria-haspopup="dialog" aria-label={episode ? 'Read more about ' + name : undefined}
            onClick={() => setOpen(true)}>Read more</button>}
        {open && <FullSynopsis name={name} text={text} notes={notes} close={() => setOpen(false)} />}
    </>;
}
