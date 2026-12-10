<?php
/**
 * Imports Moodle question XML into the system-context question bank.
 *
 *   docker compose exec -T docker-moodle-app \
 *       php /scripts/import_questions.php /repo/moodle/prototype_riscv_ripes.xml
 *
 * Why this exists: the documented TA workflow is Question bank -> Import in the
 * browser, and that stays the documented workflow. This script is for VERIFYING
 * a build -- it does the identical thing through qformat_xml, the same class the
 * web importer uses, so a failure here is a real failure rather than a clicking
 * mistake. It makes "does this XML actually import?" a one-liner that can be run
 * after every regeneration.
 *
 * System context is deliberate: a CodeRunner prototype is visible to questions
 * in its own context or any child, so a prototype in the system context is
 * usable from every course. That is also where it should live in a real
 * deployment.
 */

define('CLI_SCRIPT', true);
require('/var/www/html/config.php');
require_once($CFG->libdir . '/questionlib.php');
require_once($CFG->dirroot . '/question/format/xml/format.php');

$args = array_slice($argv, 1);
$purge = in_array('--purge', $args, true);
$args = array_values(array_filter($args, fn($a) => $a !== '--purge'));

if (!$args) {
    fwrite(STDERR, "usage: import_questions.php [--purge] <file.xml> [...]\n"
                 . "  --purge  delete existing CodeRunner questions in the system\n"
                 . "           context first, so re-importing does not pile up\n"
                 . "           duplicates (a duplicate PROTOTYPE breaks every\n"
                 . "           question derived from it)\n");
    exit(2);
}

// The importer runs capability checks, so it needs a real user in the session.
// Without this it aborts with "No guests here!" from deep inside the parser.
\core\session\manager::set_user(get_admin());

$context = context_system::instance();
// Returns the default category object itself, not a list of them -- reset()ing
// it yields the first *property* and produces an unhelpful "Invalid context id"
// from deep inside the importer.
$category = question_make_default_categories([$context]);
if (empty($category->id)) {
    fwrite(STDERR, "could not obtain a question category in the system context\n");
    exit(1);
}

if ($purge) {
    // Prototypes last: deleting a prototype while its children still exist is
    // the state that produces "missing or duplicate prototype" everywhere.
    $existing = \qtype_coderunner\bulk_tester::get_all_coderunner_questions_in_context(
        $context->id, 1);
    $derived = $prototypes = [];
    foreach ($existing as $q) {
        $id = $q->questionid ?? $q->id;
        $isproto = $DB->get_field('question_coderunner_options', 'prototypetype',
                                  ['questionid' => $id]);
        if ($isproto) {
            $prototypes[] = $id;
        } else {
            $derived[] = $id;
        }
    }
    foreach (array_merge($derived, $prototypes) as $id) {
        question_delete_question($id);
    }
    printf("purged %d question(s) (%d derived, %d prototype)\n",
           count($derived) + count($prototypes), count($derived), count($prototypes));
}

$failed = 0;
foreach ($args as $file) {
    if (!is_readable($file)) {
        fwrite(STDERR, "cannot read $file\n");
        $failed++;
        continue;
    }

    $before = $DB->count_records('question');

    $qformat = new qformat_xml();
    $qformat->setContexts([$context]);
    $qformat->setCourse($SITE);
    $qformat->setCategory($category);
    $qformat->setFilename($file);
    $qformat->setRealfilename(basename($file));
    $qformat->setMatchgrades('error');
    $qformat->setCatfromfile(false);
    $qformat->setContextfromfile(false);
    $qformat->setStoponerror(true);

    ob_start();                      // the importer echoes progress as HTML
    $ok = $qformat->importpreprocess()
       && $qformat->importprocess()
       && $qformat->importpostprocess();
    $noise = ob_get_clean();

    $added = $DB->count_records('question') - $before;

    if ($ok) {
        printf("OK    %-32s %d question(s) imported\n", basename($file), $added);
    } else {
        printf("FAIL  %-32s\n", basename($file));
        fwrite(STDERR, strip_tags($noise) . "\n");
        $failed++;
    }
}

exit($failed === 0 ? 0 : 1);
