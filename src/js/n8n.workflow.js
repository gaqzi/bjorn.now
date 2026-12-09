/**
 * Structural changes to the n8n workflow, so that a workflow pulled from the
 * server can be brought up to date before its expressions are filled in.
 */

export const telegramTextNodeId = 'ea2afc1b-8446-40ae-a9f1-46f008d8a7a4',
    telegramHasPhotoNodeId = 'fe3062f5-a129-4115-9fa5-38d7989e9bb4',
    telegramPhotoNodeId = '9a6825f5-4701-42dc-912b-8599da00b824';

const triggerName = 'RSS Feed Trigger',
    hasPhotoName = 'Scrap has a photo?',
    photoName = 'Send a photo';

/**
 * Route the Telegram text message through an IF node that sends scraps with
 * a photo to a Send Photo node instead. The expressions are left empty for
 * update_n8n_workflow.js to fill in. A workflow that has the nodes already
 * is returned as it is.
 *
 * @param workflow {{nodes: object[], connections: object}}
 * @returns {{nodes: object[], connections: object}} a new workflow
 */
export function withTelegramPhotoNodes(workflow) {
    if (workflow.nodes.some((node) => node.id === telegramHasPhotoNodeId)) {
        return structuredClone(workflow);
    }

    let textNode = workflow.nodes.find((node) => node.id === telegramTextNodeId);
    if (!textNode) {
        throw new Error(`Telegram text node not found (id=${telegramTextNodeId})`);
    }

    let [x, y] = textNode.position;

    let hasPhotoNode = {
        parameters: {
            conditions: {
                options: {caseSensitive: true, leftValue: '', typeValidation: 'strict', version: 2},
                conditions: [{
                    id: '0a5958d2-0167-4eba-b007-e72ff1acb2e3',
                    leftValue: '',
                    rightValue: '',
                    operator: {type: 'string', operation: 'notEmpty', singleValue: true},
                }],
                combinator: 'and',
            },
            options: {},
        },
        type: 'n8n-nodes-base.if',
        typeVersion: 2.2,
        position: [x, y],
        id: telegramHasPhotoNodeId,
        name: hasPhotoName,
    };

    let photoNode = {
        parameters: {
            operation: 'sendPhoto',
            chatId: textNode.parameters.chatId,
            file: '',
            additionalFields: {caption: '', parse_mode: 'HTML'},
        },
        type: 'n8n-nodes-base.telegram',
        typeVersion: 1.2,
        position: [x + 224, y + 100],
        id: telegramPhotoNodeId,
        name: photoName,
        webhookId: 'e4c68f81-ed1a-41ca-8e72-6966e03fc956',
        retryOnFail: false,
        credentials: structuredClone(textNode.credentials),
        onError: 'continueErrorOutput',
    };

    let updated = structuredClone(workflow);

    updated.nodes = updated.nodes.map((node) =>
        node.id === telegramTextNodeId ? {...node, position: [x + 224, y - 96]} : node
    );
    updated.nodes.push(hasPhotoNode, photoNode);

    updated.connections[triggerName].main[0] = updated.connections[triggerName].main[0].map((conn) =>
        conn.node === textNode.name ? {...conn, node: hasPhotoName} : conn
    );
    updated.connections[hasPhotoName] = {
        main: [
            [{node: photoName, type: 'main', index: 0}],
            [{node: textNode.name, type: 'main', index: 0}],
        ],
    };
    updated.connections[photoName] = {main: [[], []]};

    return updated;
}
