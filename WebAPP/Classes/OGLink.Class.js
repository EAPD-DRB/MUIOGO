import { Ogc } from "./Ogc.Class.js";
import { Base } from "./Base.Class.js";

// Requests of the link page. The linker itself runs as a separate process on this
// computer; these only start it, ask how far it is, and find the pages it wrote.
export class OGLinkApi {

    static getChoices() {
        return Ogc._request('GET', 'oglink/choices');
    }

    static getJob() {
        return Ogc._request('GET', 'oglink/job');
    }

    static startJob(command, options) {
        return Ogc._request('POST', 'oglink/job', { command: command, options: options });
    }

    static stopJob() {
        return Ogc._request('POST', 'oglink/stopJob', {});
    }

    static getScenarios() {
        return Ogc._request('GET', 'oglink/scenarios');
    }

    static pageUrl(page) {
        return Base.apiUrl() + 'oglink/pages/' + page.split('/').map(encodeURIComponent).join('/');
    }
}
