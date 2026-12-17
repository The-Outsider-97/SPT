export function orderedSections(order, sections) {
    const positions = new Map(order.map((id, i) => [id, i]));
    const first = (s) => Math.min(Infinity, ...s.slide_ids.map(id => positions.get(id) ?? Infinity));
    return [...sections].sort((a, b) => {
        const x = first(a), y = first(b);
        return x === y ? 0 : x - y;
    });
}
/** Assign distinct checked slides to an existing/new section, or null for unassigned. */
export function assignSections(order, sections, ids, target, create) {
    const valid = new Set(order), wanted = new Set(ids);
    if (!wanted.size || wanted.size !== ids.length || ids.some(id => !valid.has(id)))
        throw Error("Select distinct slides in this deck.");
    const existing = target === null ? undefined : sections.find(s => s.id === target);
    if (create && (target !== create.id || existing || !create.name.trim() || create.name.length > 250))
        throw Error("Enter a valid new section name.");
    if (target !== null && !existing && !create)
        throw Error("The destination section no longer exists.");
    const operations = [];
    for (const section of sections) {
        const members = new Set(section.slide_ids);
        for (const id of wanted)
            if (section.id === target)
                members.add(id);
            else
                members.delete(id);
        const next = order.filter(id => members.has(id));
        if (next.length !== section.slide_ids.length || next.some((id, i) => id !== section.slide_ids[i])) {
            operations.push({ op: "update_section", section_id: section.id, updates: { slide_ids: next } });
        }
    }
    if (create)
        operations.push({ op: "add_section", section_id: create.id, name: create.name.trim(), slide_ids: order.filter(id => wanted.has(id)) });
    return operations;
}
/** Move the section's slides as a stable block, before/after a surviving slide. */
export function moveSection(order, section, target, after) {
    const members = new Set(section.slide_ids);
    if (!members.size || members.has(target) || !order.includes(target) || [...members].some(id => !order.includes(id))) {
        throw Error("Choose a destination outside the section in this deck.");
    }
    const block = order.filter(id => members.has(id));
    const rest = order.filter(id => !members.has(id));
    const index = rest.indexOf(target) + (after ? 1 : 0);
    return [...rest.slice(0, index), ...block, ...rest.slice(index)];
}
/** A section can move past its preceding/following slide, without crossing deck boundaries. */
export function sectionNeighbor(order, section, delta) {
    const members = new Set(section.slide_ids);
    const indices = order.flatMap((id, i) => members.has(id) ? [i] : []);
    if (!indices.length)
        return undefined;
    return order[(delta < 0 ? indices[0] : indices[indices.length - 1]) + delta];
}
