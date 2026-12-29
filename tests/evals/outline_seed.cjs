// Executed only in the disposable, network-isolated Outline container.
require("./build/server/scripts/bootstrap");
const { Team, User, ApiKey, Collection, Document } = require("./build/server/models");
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
            scope: ["/api/auth.info", "/api/documents.search", "/api/documents.info", "/api/documents.list"],
        });
        keys.push(key.value);
    }
    const owner = { teamId: team.id, createdById: users[0] };
    const personal = await Collection.create({ ...owner, name: "Personal", ownerId: users[0], permission: null });
    const text = "Orion Prüfmarker: Bernstein";
    const doc = await Document.create({
        ...owner, collectionId: personal.id, lastModifiedById: users[0], title: "Orion",
        text, content: parser.parse(text).toJSON(), publishedAt: new Date(),
    });
    const shared = await Collection.create({ ...owner, name: "Labor", permission: "read" });
    const ids = [];
    for (const [title, body] of corpus) {
        const parentDocumentId = title.startsWith("Standort ") && ids.length > 18 ? ids.at(-1) : null;
        const item = await Document.create({
            ...owner, collectionId: shared.id, lastModifiedById: users[0], title, parentDocumentId,
            text: body, content: parser.parse(body).toJSON(), publishedAt: new Date(),
        });
        ids.push(item.id);
    }
    return { users, keys, private: doc.id, ids };
}

seed(JSON.parse(process.env.LAB_CORPUS)).then(result => {
    process.stdout.write("LAB_RESULT:" + JSON.stringify(result), () => process.exit(0));
}).catch(error => {
    console.error(error.name, error.errors?.map(item => item.path));
    process.exit(1);
});
