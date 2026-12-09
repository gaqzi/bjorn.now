import {describe, test} from 'node:test';
import assert from 'node:assert/strict';

import {withTelegramPhotoNodes} from './n8n.workflow.js';

function textNode(overrides = {}) {
    return {
        parameters: {chatId: '@channel', text: '=text'},
        type: 'n8n-nodes-base.telegram',
        typeVersion: 1.2,
        position: [200, -100],
        id: 'ea2afc1b-8446-40ae-a9f1-46f008d8a7a4',
        name: 'Send a text message',
        credentials: {telegramApi: {id: 'cred-1', name: 'Bot'}},
        ...overrides,
    }
}

function triggerNode() {
    return {id: 'trigger-1', name: 'RSS Feed Trigger', type: 'n8n-nodes-base.rssFeedReadTrigger'}
}

/**
 * The workflow as it is on the server before the photo nodes were added
 */
function workflow(overrides = {}) {
    return {
        nodes: [triggerNode(), textNode()],
        connections: {
            'RSS Feed Trigger': {
                main: [[
                    {node: 'Send a text message', type: 'main', index: 0},
                    {node: 'Create a status', type: 'main', index: 0},
                ]],
            },
            'Send a text message': {main: [[], []]},
        },
        ...overrides,
    }
}

function hasPhotoNode() {
    return {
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
        position: [200, -100],
        id: 'fe3062f5-a129-4115-9fa5-38d7989e9bb4',
        name: 'Scrap has a photo?',
    }
}

function photoNode() {
    return {
        parameters: {
            operation: 'sendPhoto',
            chatId: '@channel',
            file: '',
            additionalFields: {caption: '', parse_mode: 'HTML'},
        },
        type: 'n8n-nodes-base.telegram',
        typeVersion: 1.2,
        position: [424, 0],
        id: '9a6825f5-4701-42dc-912b-8599da00b824',
        name: 'Send a photo',
        webhookId: 'e4c68f81-ed1a-41ca-8e72-6966e03fc956',
        retryOnFail: false,
        credentials: {telegramApi: {id: 'cred-1', name: 'Bot'}},
        onError: 'continueErrorOutput',
    }
}

function photoWorkflow() {
    return workflow({
        nodes: [triggerNode(), textNode({position: [424, -196]}), hasPhotoNode(), photoNode()],
        connections: {
            'RSS Feed Trigger': {
                main: [[
                    {node: 'Scrap has a photo?', type: 'main', index: 0},
                    {node: 'Create a status', type: 'main', index: 0},
                ]],
            },
            'Send a text message': {main: [[], []]},
            'Scrap has a photo?': {
                main: [
                    [{node: 'Send a photo', type: 'main', index: 0}],
                    [{node: 'Send a text message', type: 'main', index: 0}],
                ],
            },
            'Send a photo': {main: [[], []]},
        },
    })
}

describe('withTelegramPhotoNodes', () => {
    test('a workflow without the photo nodes gets them, routed in front of the text message', () => {
        let actual = withTelegramPhotoNodes(workflow())

        assert.deepEqual(actual, photoWorkflow())
    })

    test('a workflow that already has the photo nodes is left as it is', () => {
        let actual = withTelegramPhotoNodes(photoWorkflow())

        assert.deepEqual(actual, photoWorkflow())
    })
})
