const plain = (o) => {
    const t = o.transform;
    return o.kind === "group" && !o.parent_id && o.visible !== false && !o.bounds.x && !o.bounds.y &&
        (!t || (t.scale_x === 1 && t.scale_y === 1 && !t.rotation && !t.skew_x && !t.skew_y));
};
/** Mark each member with its group and leave the group records out of the lists. */
export function readGroups(slide) {
    const groups = new Map(slide.elements.filter(plain).map((o) => [o.id, o.name]));
    for (const o of slide.elements) {
        if (!o.parent_id || !groups.has(o.parent_id))
            continue;
        o.group = o.parent_id;
        o.groupName = groups.get(o.parent_id);
        o.parent_id = null;
    }
    slide.elements = slide.elements.filter((o) => o.kind !== "group");
    const shown = new Set(slide.elements.map((o) => o.id));
    slide.object_ids = slide.object_ids.filter((id) => shown.has(id));
}
export const canGroup = (objects) => objects.length > 1 && objects.every((o) => !o.locked && !o.parent_id) && !(objects[0].group && objects.every((o) => o.group === objects[0].group));
export const canUngroup = (objects) => objects.some((o) => o.group || o.parent_id);
