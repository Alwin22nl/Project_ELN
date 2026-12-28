from flask import (
    Blueprint,
    flash,
    render_template,
    request
)

from helper import permission_required_any

from repositories.batch_search_repository import BatchSearchRepository
from services.batch_search_service import AmbiguousMixBatchError, BatchSearchService

batch_search_bp = Blueprint(
    "batch_search",
    __name__
)

repository = BatchSearchRepository()
service = BatchSearchService(repository)

@batch_search_bp.route("/batch_search",methods=["GET", "POST"])
@permission_required_any("batch_search.quick", "batch_search.page")
def batch_search():

    batch = None
    batches = []
    results = []
    remarks = []
    workspace = None
    searched_batch = ""

    if request.method == "POST":
        batch_nr = request.form["batch_nr"].strip()
        searched_batch = batch_nr
        try:
            (
                batch,
                batches,
                results,
                remarks
            ) = service.search_batch(batch_nr)
            if batch:
                workspace = service.get_workspace(batches, results)
        except AmbiguousMixBatchError as error:
            flash(str(error), "error")

    return render_template(
        "batch_search.html",
        batch=batch,
        batches=batches,
        results=results,
        remarks=remarks,
        workspace=workspace,
        searched_batch=searched_batch
    )