const MAX = 1_000_000_000;
function scalar(value) {
    if (typeof value === "boolean" || (typeof value === "number" && Number.isFinite(value) && Math.abs(value) <= MAX) ||
        (typeof value === "string" && Array.from(value).length <= 1024 && !/[\uD800-\uDFFF]/u.test(value)))
        return value;
    throw Error("Expected a bounded boolean, finite number or string.");
}
function number(value) {
    if (typeof value !== "number")
        throw Error("Expected a number.");
    return value;
}
function bool(value) {
    if (typeof value !== "boolean")
        throw Error("Expected a boolean.");
    return value;
}
function string(value) {
    if (typeof value !== "string")
        throw Error("Expected a string.");
    return value;
}
export function evaluate(expr, values) {
    let count = 0;
    function walk(node, depth) {
        if (++count > 64 || depth > 12)
            throw Error("Interaction expression exceeds its complexity budget.");
        if ("literal" in node)
            return scalar(node.literal);
        if ("var" in node) {
            if (!Object.hasOwn(values, node.var))
                throw Error("Unknown session variable.");
            return scalar(values[node.var]);
        }
        const { op, args } = node;
        if (args.length !== (op === "not" ? 1 : 2))
            throw Error("Invalid expression operator arity.");
        const a = walk(args[0], depth + 1);
        if (op === "not")
            return !bool(a);
        if (op === "and")
            return bool(a) && bool(walk(args[1], depth + 1));
        if (op === "or")
            return bool(a) || bool(walk(args[1], depth + 1));
        const b = walk(args[1], depth + 1);
        switch (op) {
            case "add": return scalar(number(a) + number(b));
            case "subtract": return scalar(number(a) - number(b));
            case "multiply": return scalar(number(a) * number(b));
            case "divide":
                if (number(b) === 0)
                    throw Error("Division by zero in interaction expression.");
                return scalar(number(a) / number(b));
            case "lt": return number(a) < number(b);
            case "le": return number(a) <= number(b);
            case "gt": return number(a) > number(b);
            case "ge": return number(a) >= number(b);
            case "eq":
            case "ne":
                if (typeof a !== typeof b)
                    throw Error("Equality requires matching scalar types.");
                return op === "eq" ? a === b : a !== b;
            default: throw Error("Unsupported expression operator.");
        }
    }
    return walk(expr, 1);
}
export function display(value) {
    if (typeof value !== "number")
        return String(value);
    const scaled = Math.floor(value * 1_000_000 + 0.5);
    const whole = Math.floor(Math.abs(scaled) / 1_000_000), fraction = Math.abs(scaled) % 1_000_000;
    return (scaled < 0 ? "-" : "") + String(whole) + (fraction ? "." + String(fraction).padStart(6, "0").replace(/0+$/, "") : "");
}
function checked(v, value) {
    const result = scalar(value);
    if (typeof result !== v.type)
        throw Error("Session variable value has the wrong type.");
    if (typeof result === "number" && (result < (v.min ?? -MAX) || result > (v.max ?? MAX)))
        throw Error("Session variable is outside its bounds.");
    return result;
}
export function initial(records) {
    const values = Object.create(null);
    for (const v of records)
        values[v.id] = checked(v, v.derived ? evaluate(v.derived, values) : v.default);
    return values;
}
function recompute(records, values) {
    for (const v of records)
        if (v.derived)
            values[v.id] = checked(v, evaluate(v.derived, values));
}
export function plan(action, records, values, feedback, bindings, canReturn, canCue) {
    const staged = Object.assign(Object.create(null), values);
    const steps = !action.condition || bool(evaluate(action.condition, staged)) ? action.steps : action.else_steps ?? [];
    if (steps.length > 16)
        throw Error("An action list contains at most 16 steps.");
    let terminal;
    for (const step of steps) {
        switch (step.op) {
            case "set": {
                const v = records.find(r => r.id === step.variable);
                if (!v || v.derived)
                    throw Error("Only existing mutable variables can be assigned.");
                staged[v.id] = checked(v, evaluate(step.value, staged));
                recompute(records, staged);
                break;
            }
            case "feedback":
                feedback = string(evaluate(step.value, staged));
                break;
            case "dismiss_feedback":
                feedback = "";
                break;
            case "return":
                if (!canReturn)
                    throw Error("There is no previous slide visit to return to.");
                terminal = step;
                break;
            case "cue":
                if (!canCue)
                    throw Error("There is no remaining cue on this slide.");
                terminal = step;
                break;
            case "navigate":
                terminal = step;
                break;
            default: throw Error("Unknown declarative action step.");
        }
        if (terminal && step !== steps[steps.length - 1])
            throw Error("Navigation or cue advancement must be the final step.");
    }
    for (const binding of bindings) {
        if (binding.text)
            evaluate(binding.text, staged);
        if (binding.visible)
            bool(evaluate(binding.visible, staged));
    }
    return { values: staged, feedback, terminal };
}
export function bindScene(scene, values) {
    const commands = scene.commands.flatMap(command => {
        const binding = command.session_binding;
        if (!binding)
            return [command];
        if (binding.visible && !bool(evaluate(binding.visible, values)))
            return [];
        if (!binding.text)
            return [command];
        const copy = structuredClone(command);
        copy.payload.paragraphs[0].runs[0].text = display(evaluate(binding.text, values));
        return [copy];
    });
    return { ...scene, commands };
}
/** Identical bounded staged event semantics to native spt_interactions.dispatch. */
export function dispatch(actions, records, values, feedback, bindings, event, before) {
    if (!["slide_enter", "slide_leave", "cue_complete", "variable_change"].includes(event) || actions.length > 32)
        throw Error("Invalid automatic event batch.");
    let staged = Object.assign(Object.create(null), values);
    const changed = new Set(Object.keys(staged).filter(key => before && before[key] !== staged[key]));
    const fired = new Set();
    function apply(index, action) {
        const previous = staged;
        const result = plan(action, records, staged, feedback, bindings, false, false);
        if (result.terminal)
            throw Error("Automatic events cannot navigate, return or advance cues.");
        staged = result.values;
        feedback = result.feedback;
        for (const key of Object.keys(staged))
            if (previous[key] !== staged[key])
                changed.add(key);
        fired.add(index);
    }
    if (event !== "variable_change")
        actions.forEach((action, index) => {
            if (action.trigger === event)
                apply(index, action);
        });
    for (;;) {
        const index = actions.findIndex((a, i) => !fired.has(i) && a.trigger === "variable_change" && changed.has(a.watch ?? ""));
        if (index < 0)
            break;
        apply(index, actions[index]);
    }
    return { values: staged, feedback };
}
