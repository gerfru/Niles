// Executed only in the disposable, network-isolated Outline container.
require("./build/server/scripts/bootstrap");
const { Team, User, ApiKey, Collection, Document, Attachment } = require("./build/server/models");
const { parser } = require("./build/server/editor");

async function seed(corpus) {
    const team = await Team.create({ name: "Niles Lab" });
    const users = [];
    const keys = [];
    for (const name of ["Alpha", "Beta"]) {
        const user = await User.create({ name, email: `${name}@example.invalid`, teamId: team.id, role: "member" });
        users.push(user.id);
        const key = await ApiKey.create({
            name: "Niles Lab", userId: user.id,
            scope: ["/api/auth.info", "/api/documents.info", "/api/documents.list",
                ...(process.env.LAB_PREVIEW === "1" ? ["/api/attachments.list", "/api/attachments.redirect"] : []),
                ...(process.env.LAB_COMPARE === "1" ? ["/api/documents.search"] : [])],
        });
        keys.push(key.value);
    }
    const owner = { teamId: team.id, createdById: users[0] };
    const personal = await Collection.create({ ...owner, name: "Personal", ownerId: users[0], permission: null });
    const image = process.env.LAB_PREVIEW === "1" ? require("crypto").randomUUID() : null;
    if (!process.env.LAB_PRIVATE_MARKER) throw new Error("Missing private lab marker");
    const text = `Orion Prüfmarker: ${process.env.LAB_PRIVATE_MARKER}` + (image ? `\n\n![Labor](/api/attachments.redirect?id=${image})` : "");
    const doc = await Document.create({
        ...owner, collectionId: personal.id, lastModifiedById: users[0], title: "Orion",
        text, content: parser.parse(text).toJSON(), publishedAt: new Date(),
    });
    if (image) {
        const storage = require("./build/server/storage/files").default;
        const body = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=", "base64");
        const key = `uploads/${users[0]}/${image}/test.png`;
        const contentType = "image/png";
        await Attachment.create({id: image, key, userId: users[0], teamId: team.id, documentId: doc.id, contentType, size: body.length, acl: "private"});
        await storage.store({body, contentType, key});
    }
    const collections = new Map();
    const ids = [];
    for (const [title, body, parent, name = "Labor", createdAt, updatedAt] of corpus) {
        if (!collections.has(name)) {
            collections.set(name, await Collection.create({ ...owner, name, permission: "read" }));
        }
        const parentDocumentId = parent === null ? null : parent !== undefined ? ids[parent] :
            title.startsWith("Standort ") && ids.length > 18 ? ids.at(-1) : null;
        const item = await Document.create({
            ...owner, collectionId: collections.get(name).id, lastModifiedById: users[0], title, parentDocumentId,
            text: body, content: parser.parse(body).toJSON(), publishedAt: createdAt || new Date(),
            ...(createdAt ? { createdAt, updatedAt } : {}),
        }, { silent: Boolean(createdAt) });
        ids.push(item.id);
    }
    return { users, keys, private: doc.id, ids, image };
}

seed(JSON.parse(require("fs").readFileSync(0, "utf8"))).then(result => {
    process.stdout.write("LAB_RESULT:" + JSON.stringify(result), () => process.exit(0));
}).catch(error => {
    console.error(error.name, error.errors?.map(item => item.path));
    process.exit(1);
});
