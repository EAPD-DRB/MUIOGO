import { Ogc } from "./Ogc.Class.js";
import { Base } from "./Base.Class.js";

// Requests of the link page. The linker itself runs as a separate process on this
// computer; these only start it, ask how far it is, and find the pages it wrote.
const ask = (...request) => Ogc._request(...request).catch(error => {
    throw /could not be reached/.test(error) ? 'MUIOGO does not answer. Is it still running?' : error;
});

export class OGLinkApi {

    static getChoices() {
        return ask('GET', 'oglink/choices');
    }

    static getJob() {
        return ask('GET', 'oglink/job');
    }

    static startJob(command, options) {
        return ask('POST', 'oglink/job', { command: command, options: options });
    }

    static stopJob() {
        return ask('POST', 'oglink/stopJob', {});
    }

    static getScenarios() {
        return ask('GET', 'oglink/scenarios');
    }

    // What the page of a run that goes on shows now, or null. It is a script, for a page opened by itself.
    static getProgress(page) {
        return fetch(OGLinkApi.pageUrl(page.replace(/loop\.html$/, 'loop_data.js'))).then(answer => answer.text())
            .then(text => JSON.parse(/^oglinkLoop\((.*)\);\s*$/s.exec(text)[1])).catch(() => null);
    }

    static pageUrl(page) {
        return Base.apiUrl() + 'oglink/pages/' + page.split('/').map(encodeURIComponent).join('/');
    }
}
